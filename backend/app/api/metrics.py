"""Metrik format Prometheus untuk job AI, kuota, dan dokumen.

Hanya untuk jaringan internal: Caddy membalas 404 untuk /metrics, jadi tidak terjangkau dari internet.
Nilai dihitung dari database saat diminta; murah untuk ukuran data home server.
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from sqlalchemy import text

from app import __version__
from app.core.config import Settings, get_settings
from app.db.session import engine_for

router = APIRouter()

_QUERIES = {
    "jobs": "SELECT type, status, count(*) FROM ai_jobs GROUP BY type, status",
    "oldest": (
        "SELECT coalesce(extract(epoch FROM now() - min(run_after)), 0) FROM ai_jobs "
        "WHERE status = 'queued' AND run_after <= now()"
    ),
    "failed": (
        "SELECT type, coalesce(error_code, 'unknown'), count(*) FROM ai_jobs "
        "WHERE status = 'failed' AND updated_at > now() - interval '24 hours' GROUP BY 1, 2"
    ),
    "quota": "SELECT scope, count FROM ai_usage_daily WHERE scope IN ('global', 'global:idx') AND day = :day",
    # Scope pengguna untuk AI generatif adalah UUID polos (lihat ai.generative_scopes); indexing memakai idx:.
    "users_today": (
        "SELECT count(*) FROM ai_usage_daily WHERE day = :day AND count > 0 "
        "AND scope NOT LIKE 'global%' AND scope NOT LIKE 'idx:%'"
    ),
    "documents": "SELECT status, count(*) FROM document_versions GROUP BY status",
}


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


class _Writer:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def metric(self, name: str, help_text: str, samples: list[tuple[dict[str, str], float]]) -> None:
        self.lines.append(f"# HELP {name} {help_text}")
        self.lines.append(f"# TYPE {name} gauge")
        for labels, value in samples:
            label_text = ",".join(f'{k}="{_escape(v)}"' for k, v in labels.items())
            self.lines.append(f"{name}{{{label_text}}} {value:g}" if label_text else f"{name} {value:g}")

    def render(self) -> str:
        return "\n".join(self.lines) + "\n"


def collect(settings: Settings) -> str:
    out = _Writer()
    out.metric("studyflow_info", "Versi backend", [({"version": __version__}, 1)])
    if not settings.database_url:
        out.metric("studyflow_database_up", "Database terjangkau", [({}, 0)])
        return out.render()
    today = datetime.now(UTC).date()
    try:
        with engine_for(settings.database_url).connect() as conn:
            jobs = conn.execute(text(_QUERIES["jobs"])).all()
            oldest = float(conn.execute(text(_QUERIES["oldest"])).scalar_one())
            failed = conn.execute(text(_QUERIES["failed"])).all()
            quota = dict(conn.execute(text(_QUERIES["quota"]), {"day": today}).all())
            users_today = conn.execute(text(_QUERIES["users_today"]), {"day": today}).scalar_one()
            documents = conn.execute(text(_QUERIES["documents"])).all()
    except Exception:  # noqa: BLE001 - cukup laporkan database tidak terjangkau
        out.metric("studyflow_database_up", "Database terjangkau", [({}, 0)])
        return out.render()

    out.metric("studyflow_database_up", "Database terjangkau", [({}, 1)])
    out.metric("studyflow_ai_jobs", "Jumlah job AI per jenis dan status",
               [({"type": t, "status": s}, n) for t, s, n in jobs])
    out.metric("studyflow_ai_queue_oldest_seconds", "Umur job siap jalan tertua yang belum diambil", [({}, oldest)])
    out.metric("studyflow_ai_jobs_failed_24h", "Job AI gagal dalam 24 jam terakhir per jenis dan kode galat",
               [({"type": t, "error_code": e}, n) for t, e, n in failed])
    out.metric("studyflow_ai_quota_used", "Kuota global terpakai hari ini (UTC): generate = rangkuman/kuis/jawaban",
               [({"kind": "generate"}, quota.get("global", 0)), ({"kind": "index"}, quota.get("global:idx", 0))])
    out.metric("studyflow_ai_quota_limit", "Batas kuota global per hari",
               [({"kind": "generate"}, settings.ai_global_daily_limit),
                ({"kind": "index"}, settings.index_global_daily_limit)])
    out.metric("studyflow_ai_active_users_today", "Pengguna yang memakai AI hari ini", [({}, users_today)])
    out.metric("studyflow_document_versions", "Versi dokumen PDF per status",
               [({"status": s}, n) for s, n in documents])
    return out.render()


@router.get("/metrics", include_in_schema=False)
def metrics(settings: Annotated[Settings, Depends(get_settings)]) -> PlainTextResponse:
    return PlainTextResponse(collect(settings), media_type="text/plain; version=0.0.4")

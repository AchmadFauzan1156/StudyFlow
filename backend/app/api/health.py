from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text

from app import __version__
from app.core.config import Settings, get_settings
from app.db.session import engine_for
from app.providers.factory import provider_mode

router = APIRouter()

# Job yang siap dijalankan tetapi belum diambil selama ini dianggap tanda worker mati atau macet.
QUEUE_STALL_MINUTES = 10


class HealthResponse(BaseModel):
    status: str
    version: str
    environment: str
    ai_mode: str


class ReadyResponse(BaseModel):
    status: str
    checks: dict[str, str]


def _health(settings: Settings) -> HealthResponse:
    # Tidak pernah memuat rahasia; ai_mode hanya "unconfigured", "demo", atau "live".
    return HealthResponse(
        status="ok",
        version=__version__,
        environment=settings.app_env.value,
        ai_mode=provider_mode(settings),
    )


@router.get("/health", response_model=HealthResponse)
def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Dipertahankan untuk klien dan konfigurasi hosting lama; sama dengan /health/live."""
    return _health(settings)


@router.get("/health/live", response_model=HealthResponse)
def live(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Proses API hidup. Tidak menyentuh database, jadi aman dipakai untuk restart otomatis."""
    return _health(settings)


@router.get("/health/ready", response_model=ReadyResponse, responses={503: {"model": ReadyResponse}})
def ready(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> JSONResponse:
    """Siap melayani: database terjangkau, worker tertanam hidup, dan antrean job tidak macet."""
    checks: dict[str, str] = {}

    if not settings.database_url:
        checks["database"] = "unconfigured"
        checks["queue"] = "skipped"
    else:
        try:
            with engine_for(settings.database_url).connect() as conn:
                conn.execute(text("SELECT 1"))
                stalled = conn.execute(
                    text(
                        "SELECT count(*) FROM ai_jobs WHERE status = 'queued' "
                        "AND run_after < now() - make_interval(mins => :mins)"
                    ),
                    {"mins": QUEUE_STALL_MINUTES},
                ).scalar_one()
            checks["database"] = "ok"
            checks["queue"] = "ok" if stalled == 0 else "stalled"
        except Exception:  # noqa: BLE001 - detail tidak dibocorkan; cukup tandai gagal
            checks["database"] = "unreachable"
            checks["queue"] = "unknown"

    if settings.embedded_worker:
        thread = getattr(request.app.state, "embedded_worker_thread", None)
        checks["worker"] = "ok" if thread is not None and thread.is_alive() else "stopped"
    else:
        checks["worker"] = "external"

    healthy = all(v in ("ok", "external", "skipped") for v in checks.values())
    body = ReadyResponse(status="ok" if healthy else "fail", checks=checks)
    return JSONResponse(body.model_dump(), status_code=200 if healthy else 503)

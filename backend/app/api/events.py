"""Server-Sent Events: memberi tahu aplikasi saat jawaban chat berubah status, tanpa polling.

Setiap koneksi SSE memakai satu koneksi Postgres yang LISTEN ke kanal `chat_events` (trigger migrasi 0006).
Untuk segelintir pengguna di home server ini murah; jumlah koneksi bersamaan tetap dibatasi.

Isi jawaban sengaja tidak di-stream token demi token: jawaban model diverifikasi dulu (ID sumber harus
cocok dengan potongan materi) sebelum disimpan, jadi aplikasi memuat ulang pesan setelah event `changed`.
"""

import time
import uuid
from collections.abc import AsyncIterator
from typing import Annotated

import anyio
import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.auth import CurrentUser
from app.api.errors import ApiError
from app.core.config import Settings, get_settings
from app.db.session import engine_for
from app.domain import documents

router = APIRouter(prefix="/v1")

CHANNEL = "chat_events"
HEARTBEAT_SECONDS = 15.0
# Koneksi ditutup berkala; klien menyambung ulang. Mencegah koneksi yatim yang tak terdeteksi selamanya.
MAX_STREAM_SECONDS = 300.0
MAX_STREAMS = 8
CHANGED = "event: changed\ndata: {}\n\n"
PING = ": ping\n\n"

# Menunggu NOTIFY memakai koneksi psycopg sinkron di thread tersendiri (berjalan sama di Linux dan Windows),
# dengan limiter sendiri agar tidak memakan kuota thread endpoint biasa.
_limiter = anyio.CapacityLimiter(MAX_STREAMS)

# Dihitung di dalam generator (bukan saat request diterima) agar tidak bocor bila stream tak pernah dimulai.
_active = 0


def _check_thread(settings: Settings, user_id: uuid.UUID, thread_id: uuid.UUID) -> None:
    with Session(engine_for(settings.database_url)) as session:
        documents.owned_thread(session, user_id, thread_id)


def _libpq_url(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+psycopg://", "postgresql://", 1)


def _wait_for(conn: psycopg.Connection, thread_id: str, timeout: float) -> bool:
    """Menunggu notifikasi sampai timeout; True jika ada yang menyangkut thread ini."""
    return any(n.payload == thread_id for n in conn.notifies(timeout=timeout, stop_after=50))


async def _event_stream(request: Request, settings: Settings, thread_id: uuid.UUID) -> AsyncIterator[str]:
    global _active
    _active += 1
    conn = None
    try:
        conn = await anyio.to_thread.run_sync(
            lambda: psycopg.connect(_libpq_url(settings.database_url), autocommit=True), limiter=_limiter
        )
        conn.execute(f"LISTEN {CHANNEL}")
        # Event awal: klien memuat ulang sekali, menutup celah antara GET pesan dan LISTEN.
        yield CHANGED
        deadline = time.monotonic() + MAX_STREAM_SECONDS
        while time.monotonic() < deadline and not await request.is_disconnected():
            changed = await anyio.to_thread.run_sync(
                _wait_for, conn, str(thread_id), HEARTBEAT_SECONDS, limiter=_limiter
            )
            yield CHANGED if changed else PING
    finally:
        _active -= 1
        if conn is not None:
            conn.close()


@router.get("/chat/threads/{thread_id}/events")
async def thread_events(thread_id: uuid.UUID, request: Request, user_id: CurrentUser,
                        settings: Annotated[Settings, Depends(get_settings)]) -> StreamingResponse:
    if not settings.database_url:
        raise ApiError(503, "service_unavailable", "Database belum dikonfigurasi")
    await run_in_threadpool(_check_thread, settings, user_id, thread_id)
    if _active >= MAX_STREAMS:
        raise ApiError(503, "service_unavailable", "Terlalu banyak koneksi langsung; aplikasi akan memakai polling")
    return StreamingResponse(
        _event_stream(request, settings, thread_id),
        media_type="text/event-stream",
        # Matikan buffering proxy agar event langsung sampai.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

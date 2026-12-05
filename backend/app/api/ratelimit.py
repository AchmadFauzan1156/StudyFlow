"""Batas permintaan per pengguna (jendela geser 60 detik, di memori proses API).

Cukup untuk satu proses uvicorn di home server: tujuannya menahan klien yang rusak (loop sync tanpa jeda) atau
token yang bocor, bukan membagi kuota secara adil antar-replika. Kuota AI harian tetap diatur terpisah di
database (ai_usage_daily).
"""

import math
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable

WINDOW_SECONDS = 60.0


class RateLimiter:
    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_minute = per_minute
        self.clock = clock
        self._hits: dict[uuid.UUID, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, user_id: uuid.UUID) -> float | None:
        """Mencatat satu permintaan. None = boleh; angka = detik yang harus ditunggu (permintaan ditolak)."""
        if self.per_minute <= 0:
            return None
        now = self.clock()
        with self._lock:
            hits = self._hits.setdefault(user_id, deque())
            while hits and hits[0] <= now - WINDOW_SECONDS:
                hits.popleft()
            if len(hits) >= self.per_minute:
                return max(hits[0] + WINDOW_SECONDS - now, 0.0)
            hits.append(now)
            return None

    @staticmethod
    def retry_after_header(wait: float) -> str:
        return str(max(1, math.ceil(wait)))

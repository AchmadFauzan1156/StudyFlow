"""Pelaporan galat ke Sentry, opsional. Aktif hanya bila STUDYFLOW_SENTRY_DSN diisi."""

import logging

from app import __version__
from app.core.config import Settings

logger = logging.getLogger("studyflow")


def init_sentry(settings: Settings, component: str) -> bool:
    dsn = settings.sentry_dsn.get_secret_value().strip() if settings.sentry_dsn else ""
    if not dsn:
        return False
    import sentry_sdk  # diimpor di sini agar proses tanpa Sentry tidak memuatnya

    sentry_sdk.init(
        dsn=dsn,
        environment=settings.app_env.value,
        release=f"studyflow-backend@{__version__}",
        server_name=component,
        # Jangan kirim header, cookie, IP, atau isi permintaan (catatan dan PDF pengguna).
        send_default_pii=False,
        max_request_body_size="never",
        traces_sample_rate=settings.sentry_traces_sample_rate,
    )
    sentry_sdk.set_tag("component", component)
    logger.info("Sentry aktif untuk %s", component)
    return True

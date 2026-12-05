import logging
import sys

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.monitoring import init_sentry
from app.worker.bootstrap import build_worker

logger = logging.getLogger("studyflow.worker")


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_format)
    init_sentry(settings, "worker")
    worker = build_worker(settings)
    if worker is None:
        return 1
    try:
        worker.run_forever()
    except KeyboardInterrupt:
        logger.info("Worker dihentikan")
    return 0


if __name__ == "__main__":
    sys.exit(main())

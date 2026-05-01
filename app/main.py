"""
Entrypoint — initialises DB pool, runs migrations, starts watchdog, starts uvicorn.
"""
import logging
import sys

import uvicorn

from db.connection import init_pool
from db.migrate import run_migrations
from scheduler.watcher import start_watcher
from settings import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)

logger = logging.getLogger(__name__)


def main() -> None:
    logger.info("Starting Raleigh Housing IQ")

    init_pool(settings.postgres_url)
    logger.info("DB pool initialised")

    run_migrations()
    logger.info("Migrations complete")

    observer = start_watcher(watch_dir=f"{settings.data_dir}/raw")

    try:
        uvicorn.run(
            "api.app:app",
            host="0.0.0.0",
            port=8000,
            reload=False,
            log_config=None,  # use our logging config
        )
    finally:
        observer.stop()
        observer.join()
        logger.info("Watcher stopped")


if __name__ == "__main__":
    main()

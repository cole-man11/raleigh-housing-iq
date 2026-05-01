"""
Watchdog file observer — watches data/raw/ for new CSV/TSV files and triggers
the pipeline on each new drop. Runs in a background thread.
"""
import logging
import threading
from pathlib import Path

from watchdog.events import FileSystemEventHandler, FileCreatedEvent
from watchdog.observers import Observer

from pipeline import run_pipeline

logger = logging.getLogger(__name__)

WATCHED_EXTENSIONS = {".csv", ".tsv", ".txt"}

# Debounce: ignore a file if it was processed within this many seconds
_processed: dict[str, float] = {}
_lock = threading.Lock()


class DataDropHandler(FileSystemEventHandler):
    def on_created(self, event: FileCreatedEvent) -> None:
        if event.is_directory:
            return
        path = Path(event.src_path)
        if path.suffix.lower() not in WATCHED_EXTENSIONS:
            return

        import time
        with _lock:
            last = _processed.get(str(path), 0)
            if time.time() - last < 10:
                return  # debounce duplicate events
            _processed[str(path)] = time.time()

        logger.info("New data file detected: %s — triggering pipeline", path.name)
        try:
            result = run_pipeline(source_file=str(path), trigger="file_drop")
            logger.info("Pipeline triggered by file drop: %s", result)
        except Exception:
            logger.exception("Pipeline failed for file: %s", path.name)


def start_watcher(watch_dir: str) -> Observer:
    """Start the watchdog observer. Returns the Observer so caller can stop it."""
    Path(watch_dir).mkdir(parents=True, exist_ok=True)
    observer = Observer()
    observer.schedule(DataDropHandler(), path=watch_dir, recursive=False)
    observer.start()
    logger.info("File watcher started on: %s", watch_dir)
    return observer

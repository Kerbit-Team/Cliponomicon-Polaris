"""Bodies for the child processes of the pool tests (``spawn`` imports them anew in each child)."""

import os
import time
from pathlib import Path

from app.shared.domain.workers import JobAborted


def job_like(folder: str, work_seconds: float, stop, number: int, busy) -> None:
    """Waits for «work» until asked to stop, then needs ``work_seconds`` to finish its job; notes each moment."""
    notes = Path(folder)
    (notes / f"{number}.nice").write_text(str(os.nice(0)))
    (notes / f"{number}.started").touch()
    try:
        while not stop.is_set():
            busy.value = int((notes / f"{number}.work").exists())  # the test hands out «work» with a file
            time.sleep(0.02)
        busy.value = 1
        time.sleep(work_seconds)
        (notes / f"{number}.finished").touch()
    except JobAborted:
        (notes / f"{number}.aborted").touch()
        raise

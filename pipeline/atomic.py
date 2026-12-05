"""Files written whole or not at all: the intake desk's Stop can end a pipeline run at any moment, and a
half-written page picture, cached answer or pack would break every run after it."""

import os
import threading
import time
from pathlib import Path


def temp_name(dest: Path, suffix: str = "") -> Path:
    """A temporary file beside `dest`, its own for this process and thread. `suffix` defaults to the
    destination's (a page picture must end in .png for PyMuPDF to write PNG)."""
    return dest.with_name(f"{dest.stem}.{os.getpid()}-{threading.get_ident()}.part{suffix or dest.suffix}")


def move_into_place(tmp: Path, dest: Path, tries: int = 5) -> None:
    """Rename a finished temporary file to `dest`. Windows refuses while another program (a virus
    scanner, the search indexer) has either file open, usually for a few milliseconds: try again."""
    for k in range(tries):
        try:
            os.replace(tmp, dest)
            return
        except PermissionError:
            if k + 1 == tries:
                raise
            time.sleep(0.05 * (k + 1))

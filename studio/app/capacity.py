"""A single heavyweight CPU job per server. Serial work has a separate owner."""
from contextlib import contextmanager
import threading

slot = threading.Lock()


@contextmanager
def heavy():
    if not slot.acquire(blocking=False):
        raise ValueError('Another model or simulation is running. Let it finish and retry.')
    try:
        yield
    finally:
        slot.release()

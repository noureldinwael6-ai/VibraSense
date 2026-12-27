"""Thread-local cooperative cancellation, also checked during iterative fits."""
from contextlib import contextmanager
from contextvars import ContextVar

_current = ContextVar("simulation_stop", default=None)


@contextmanager
def cancellable(check):
    token = _current.set(check)
    try:
        yield
    finally:
        _current.reset(token)


def checkpoint():
    check = _current.get()
    if check is not None:
        check()

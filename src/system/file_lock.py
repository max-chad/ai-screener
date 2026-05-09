from __future__ import annotations

from contextlib import contextmanager
from typing import IO, Iterator, Literal

LockMode = Literal["shared", "exclusive"]


class FileLockUnavailable(RuntimeError):
    """Raised when platform file locking is unavailable or fails."""


try:  # pragma: no cover - exercised implicitly on Linux CI/runtime.
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - Windows/non-POSIX importability guard.
    _fcntl = None  # type: ignore[assignment]


@contextmanager
def advisory_file_lock(handle: IO[object], mode: LockMode) -> Iterator[None]:
    """Take a POSIX advisory lock for an already-open file handle.

    The production runtime is Linux/POSIX. Keeping the fcntl import behind this
    helper preserves importability on non-Linux developer hosts while still
    failing closed if code tries to use lock-dependent runtime paths there.
    """

    if _fcntl is None:
        raise FileLockUnavailable("posix_file_lock_unavailable")
    if mode == "shared":
        lock_mode = _fcntl.LOCK_SH
    elif mode == "exclusive":
        lock_mode = _fcntl.LOCK_EX
    else:  # defensive; typing should prevent this in callers.
        raise ValueError(f"unknown file lock mode: {mode}")

    _fcntl.flock(handle.fileno(), lock_mode)
    try:
        yield
    finally:
        _fcntl.flock(handle.fileno(), _fcntl.LOCK_UN)

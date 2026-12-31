"""Where the readers find credentials and addresses.

A local reader uses its own environment. A server that reads for several customers
must give each read exactly one customer's values, so a scoped read sees only those
and never falls back to the environment of the process.
"""
from __future__ import annotations

import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar

_SCOPE: ContextVar[Mapping[str, str] | None] = ContextVar("aether_reader_settings", default=None)


class _Settings(Mapping):
    def _source(self) -> Mapping[str, str]:
        scoped = _SCOPE.get()
        return os.environ if scoped is None else scoped

    def __getitem__(self, name: str) -> str:
        return self._source()[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._source())

    def __len__(self) -> int:
        return len(self._source())

    def __repr__(self) -> str:  # never print a value
        return "<reader settings>"


settings = _Settings()


def scoped() -> bool:
    return _SCOPE.get() is not None


@contextmanager
def use_settings(values: Mapping[str, str]):
    """Read with these values only. Values of the surrounding process stay out of reach."""
    if any(not isinstance(k, str) or not isinstance(v, str) for k, v in values.items()):
        raise ValueError("expected text settings")
    token = _SCOPE.set(dict(values))
    try:
        yield
    finally:
        _SCOPE.reset(token)

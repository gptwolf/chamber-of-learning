from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

import httpx

from certdojo.core.bank import BankFile
from certdojo.core.models import License

USER_AGENT = "certdojo/0.1 (+https://github.com/certdojo/certdojo)"
TIMEOUT = httpx.Timeout(60.0, connect=15.0)


class ImportError_(RuntimeError):
    """Raised when an upstream source cannot be fetched or parsed."""


@runtime_checkable
class Importer(Protocol):
    """Read-only properties, so a concrete importer may narrow any of them."""

    @property
    def name(self) -> str: ...

    @property
    def title(self) -> str: ...

    @property
    def url(self) -> str: ...

    @property
    def license(self) -> License: ...

    @property
    def vendorable(self) -> bool:
        """True only when the upstream licence lets us ship the content inside the package."""

    @property
    def certs(self) -> Sequence[str]: ...

    def fetch(self, cert: str) -> BankFile: ...


IMPORTERS: dict[str, Importer] = {}


def register(importer: Importer) -> Importer:
    IMPORTERS[importer.name] = importer
    return importer


def get_importer(name: str) -> Importer:
    try:
        return IMPORTERS[name]
    except KeyError:
        raise ImportError_(f"unknown importer {name!r}; available: {', '.join(sorted(IMPORTERS))}") from None


def http_get(url: str) -> httpx.Response:
    try:
        resp = httpx.get(url, timeout=TIMEOUT, follow_redirects=True, headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise ImportError_(f"fetch failed for {url}: {exc}") from exc
    return resp

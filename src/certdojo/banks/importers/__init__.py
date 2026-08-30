"""Importers turn third-party question sets into certdojo's canonical schema.

Redistributable sources (MIT/Apache/CC-BY) may be vendored into the package. Everything else
is importer-only: fetched on the user's own machine, written to their data directory, and
never shipped by us.
"""

from __future__ import annotations

# Registration happens on import.
from certdojo.banks.importers import cloudcertprep as _cloudcertprep  # noqa: F401
from certdojo.banks.importers import ditectrev as _ditectrev  # noqa: F401
from certdojo.banks.importers import kananinirav as _kananinirav  # noqa: F401
from certdojo.banks.importers.base import IMPORTERS, Importer, ImportError_, get_importer

__all__ = ["IMPORTERS", "ImportError_", "Importer", "get_importer"]

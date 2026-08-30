#!/usr/bin/env python
"""Regenerate the question banks and notes that ship inside the package.

Only sources whose license permits redistribution are vendored (``importer.vendorable``).
Run this when upstream changes; the output is committed so `certdojo` works fully offline.

    uv run python tools/vendor_banks.py clf-c02
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from certdojo import paths
from certdojo.banks.importers import IMPORTERS, get_importer
from certdojo.core.bank import write_bank


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cert", nargs="?", default="clf-c02")
    parser.add_argument("--only", nargs="*", help="limit to these importer names")
    parser.add_argument("--notes", action="store_true", help="also refresh the notes corpus")
    args = parser.parse_args()

    total = 0
    for name, importer in sorted(IMPORTERS.items()):
        if args.only and name not in args.only:
            continue
        if not importer.vendorable:
            print(f"skip   {name}: license {importer.license.value} is not redistributable")
            continue
        if args.cert not in importer.certs:
            print(f"skip   {name}: no data for {args.cert}")
            continue
        print(f"fetch  {name} ...", flush=True)
        bank = importer.fetch(args.cert)
        out = paths.PACKAGE_BANKS / args.cert / f"{name}.json"
        n = write_bank(out, bank)
        total += n
        print(f"wrote  {out.relative_to(Path.cwd())} ({n} questions)")

    if args.notes:
        knv = get_importer("kananinirav")
        notes_dir = paths.PACKAGE_NOTES / args.cert
        notes_dir.mkdir(parents=True, exist_ok=True)
        for name, text in knv.fetch_notes().items():  # type: ignore[attr-defined]
            (notes_dir / name).write_text(text, encoding="utf-8")
            print(f"wrote  notes/{args.cert}/{name} ({len(text)} bytes)")

    print(f"\ntotal vendored questions: {total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

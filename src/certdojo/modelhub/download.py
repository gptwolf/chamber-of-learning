"""Model downloading with resume, progress and integrity recording.

Weights never live in the repository. They are pulled on demand into
``~/.cache/certdojo/models/<model-id>/`` and hashed, so a later ``certdojo models verify``
can tell a corrupt download from a good one.
"""

from __future__ import annotations

import hashlib
import json
import tarfile
from collections.abc import Callable
from pathlib import Path

import httpx

from certdojo import paths
from certdojo.modelhub.registry import Asset, ModelSpec, get_model

MANIFEST = "certdojo-manifest.json"
CHUNK = 1 << 20


class DownloadError(RuntimeError):
    pass


ProgressFn = Callable[[str, int, int], None]  # (filename, downloaded, total)


def model_dir(spec: ModelSpec) -> Path:
    return paths.models_dir() / spec.id


def manifest_path(spec: ModelSpec) -> Path:
    return model_dir(spec) / MANIFEST


def read_manifest(spec: ModelSpec) -> dict:
    path = manifest_path(spec)
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def model_status(spec: ModelSpec) -> dict:
    """What we know about a model on this machine, without touching the network."""
    directory = model_dir(spec)
    manifest = read_manifest(spec)
    present = directory.is_dir() and bool(manifest.get("files"))
    size = sum(f.stat().st_size for f in directory.rglob("*") if f.is_file()) if directory.is_dir() else 0
    return {
        "id": spec.id,
        "installed": present,
        "path": directory,
        "bytes": size,
        "files": manifest.get("files", {}),
    }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download(asset: Asset, target: Path, progress: ProgressFn | None) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    resume_from = partial.stat().st_size if partial.exists() else 0
    headers = {"User-Agent": "certdojo/0.1"}
    if resume_from:
        headers["Range"] = f"bytes={resume_from}-"
    try:
        with httpx.stream(
            "GET",
            asset.url,
            headers=headers,
            follow_redirects=True,
            timeout=httpx.Timeout(60.0, connect=20.0),
        ) as response:
            if response.status_code == 416:  # already complete
                partial.replace(target)
                return
            if response.status_code not in (200, 206):
                raise DownloadError(f"{asset.url}: HTTP {response.status_code}")
            if response.status_code == 200:
                resume_from = 0  # server ignored the range request
            total = int(response.headers.get("content-length", 0)) + resume_from
            mode = "ab" if resume_from and response.status_code == 206 else "wb"
            done = resume_from
            with partial.open(mode) as handle:
                for chunk in response.iter_bytes(CHUNK):
                    handle.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(asset.filename, done, total)
    except httpx.HTTPError as exc:
        raise DownloadError(f"{asset.url}: {exc}") from exc
    partial.replace(target)


def _extract(archive: Path, destination: Path) -> None:
    try:
        with tarfile.open(archive) as tar:
            members = tar.getmembers()
            for member in members:
                resolved = (destination / member.name).resolve()
                if not str(resolved).startswith(str(destination.resolve())):
                    raise DownloadError(f"unsafe path in archive: {member.name}")
            # data filter (py>=3.12) blocks device nodes and absolute paths.
            try:
                tar.extractall(destination, filter="data")  # type: ignore[call-arg]
            except TypeError:
                tar.extractall(destination)  # pragma: no cover - old interpreters
    except tarfile.TarError as exc:
        raise DownloadError(f"cannot extract {archive.name}: {exc}") from exc
    archive.unlink(missing_ok=True)


def ensure_model(
    model_id: str,
    *,
    progress: ProgressFn | None = None,
    force: bool = False,
) -> Path:
    """Download a model if it is not already present; return its directory."""
    spec = get_model(model_id)
    directory = model_dir(spec)
    status = model_status(spec)
    if status["installed"] and not force:
        return directory

    directory.mkdir(parents=True, exist_ok=True)
    recorded: dict[str, dict] = {}
    for asset in spec.assets:
        target = directory / asset.filename
        if not force and target.is_file() and target.stat().st_size > 0 and not asset.extract:
            pass
        else:
            _download(asset, target, progress)
        if asset.sha256:
            actual = sha256_file(target)
            if actual != asset.sha256:
                target.unlink(missing_ok=True)
                raise DownloadError(
                    f"{asset.filename}: checksum mismatch (expected {asset.sha256}, got {actual})"
                )
        if asset.extract:
            _extract(target, directory)
        else:
            recorded[asset.filename] = {
                "sha256": sha256_file(target),
                "bytes": target.stat().st_size,
            }

    if not recorded:  # extracted bundle: record whatever landed on disk
        for path in sorted(p for p in directory.rglob("*") if p.is_file() and p.name != MANIFEST):
            recorded[str(path.relative_to(directory))] = {
                "sha256": sha256_file(path),
                "bytes": path.stat().st_size,
            }

    manifest_path(spec).write_text(
        json.dumps({"id": spec.id, "license": spec.license, "files": recorded}, indent=2),
        encoding="utf-8",
    )
    return directory


def verify_model(model_id: str) -> tuple[bool, list[str]]:
    """Re-hash the installed files against the manifest written at download time."""
    spec = get_model(model_id)
    directory = model_dir(spec)
    manifest = read_manifest(spec)
    if not manifest.get("files"):
        return False, ["not installed"]
    problems: list[str] = []
    for name, meta in manifest["files"].items():
        path = directory / name
        if not path.is_file():
            problems.append(f"missing: {name}")
            continue
        if sha256_file(path) != meta["sha256"]:
            problems.append(f"corrupt: {name}")
    return not problems, problems


def remove_model(model_id: str) -> int:
    """Delete an installed model. Returns bytes reclaimed."""
    spec = get_model(model_id)
    directory = model_dir(spec)
    if not directory.is_dir():
        return 0
    freed = sum(f.stat().st_size for f in directory.rglob("*") if f.is_file())
    for path in sorted(directory.rglob("*"), reverse=True):
        if path.is_file():
            path.unlink(missing_ok=True)
        else:
            path.rmdir()
    directory.rmdir()
    return freed

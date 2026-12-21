"""Validate Pages inputs and copy only content-addressed public snapshot assets."""
import argparse
import hashlib
import os
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
_CONTENT_ASSET = re.compile(
    r"(?:catalog-[0-9a-f]{64}\.json|papers-[0-9a-f]{64}\.json(?:\.gz)?|"
    r"(?:reader|browse|compressed|search|titles|vocabulary|ranking|author|authors|matchrank|cardhint|lookup)-"
    r"[0-9a-f]{64}\.json\.gz)"
)

from app.services.snapshot import (
    MAX_FILE_BYTES, MAX_SNAPSHOT_BYTES, _atomic_write, _decompress_paper_chunk, _json_bytes, _load_entry,
    _read_json, _validate_contents, ensure_snapshot_overview, validate_snapshot,
)


def prepare_snapshot(source: Path, target: Path, *, expected_revision: str = "", single_version=False) -> dict:
    source, target = Path(source), Path(target)
    if source.resolve() == target.resolve():
        raise ValueError("Pages staging must not modify its source snapshot")
    manifest = validate_snapshot(source)
    if expected_revision and manifest["revision"] != expected_revision:
        raise ValueError("Dispatched revision does not match checked-out snapshot")
    if not manifest["paper_count"]:
        raise ValueError("Refusing to deploy an empty public paper library")
    if target.is_symlink():
        raise ValueError("Snapshot destination must not be a symlink")
    if target.exists() and (target / "manifest.json").exists():
        validate_snapshot(target)
    entries = {entry["path"]: entry["sha256"] for entry in [manifest["catalog"], *manifest["chunks"]]}
    previous = None
    previous_path = source / "previous-manifest.json"
    if not single_version and (previous_path.exists() or previous_path.is_symlink()):
        previous, _ = _read_json(previous_path, max_bytes=1024 * 1024)
        try:
            _validate_contents(source, previous)
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError("Invalid previous public snapshot") from exc
        entries.update({entry["path"]: entry["sha256"] for entry in [previous["catalog"], *previous["chunks"]]})
    from app.services.snapshot_reader import reader_entries, read_compressed_asset, load_reader_descriptor
    catalogs = {}
    compressed = {}
    for retained_manifest in [manifest, *([previous] if previous else [])]:
        catalog, _ = _load_entry(source, retained_manifest["catalog"], "catalog")
        catalogs[retained_manifest["revision"]] = catalog
        for entry in reader_entries(catalog, source):
            compressed[entry["path"]] = entry
            entries[entry["path"]] = entry["sha256"]
    files = []
    total = 0
    for name, digest in sorted(entries.items()):
        path = source / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("Unsafe snapshot asset")
        content = path.read_bytes()
        if name in compressed:
            read_compressed_asset(source, compressed[name])
        elif name.startswith("papers-") and name.endswith(".json.gz"):
            _decompress_paper_chunk(content, digest)
        elif hashlib.sha256(content).hexdigest() != digest:
            raise ValueError("Snapshot asset hash mismatch")
        total += len(content)
        if total > MAX_SNAPSHOT_BYTES:
            raise ValueError("Pages snapshot exceeds the deployment size budget")
        files.append(path)
    target.mkdir(parents=True, exist_ok=True)
    for path in files:
        destination = target / path.name
        if destination.is_symlink():
            raise ValueError("Unsafe snapshot destination")
        if destination.exists() and destination.read_bytes() != path.read_bytes():
            raise ValueError("Existing content-addressed asset is corrupt")
        if not destination.exists():
            shutil.copyfile(path, destination)
    if previous is not None:
        upgraded_previous = (previous if "overview" in catalogs[previous["revision"]]
                             else ensure_snapshot_overview(target, previous))
        if upgraded_previous["catalog"] != previous["catalog"]:
            total += (target / upgraded_previous["catalog"]["path"]).stat().st_size
    # Source validation already checked existing summaries and reader bytes.
    catalog = catalogs[manifest["revision"]]
    upgraded = manifest if "overview" in catalog else ensure_snapshot_overview(target, manifest)
    from app.services.snapshot_reader import ensure_snapshot_reader
    if (catalog.get("reader", {}).get("version") != 10
            or load_reader_descriptor(source, catalog).get("browse_chunk_size") != 128):
        upgraded = ensure_snapshot_reader(target, upgraded)
    if upgraded["catalog"] != manifest["catalog"]:
        total += (target / upgraded["catalog"]["path"]).stat().st_size
    # During a format upgrade the source assets remain in the data branch's
    # history; stage only current output plus an explicit previous revision.
    retained_names = {entry['path'] for retained_manifest in [upgraded,*([upgraded_previous] if previous else [])]
                      for entry in [retained_manifest['catalog'],*retained_manifest['chunks']]} if upgraded != manifest and previous is None else set(entries)
    if single_version:
        retained_names={entry['path'] for entry in [upgraded['catalog'],*upgraded['chunks']]}
    for retained_manifest in [upgraded, *([upgraded_previous] if previous else [])]:
        retained_names.add(retained_manifest["catalog"]["path"])
        retained_catalog, _ = _load_entry(target, retained_manifest["catalog"], "catalog")
        retained_names.update(entry["path"] for entry in reader_entries(retained_catalog, target))
    total = sum((target / name).stat().st_size for name in retained_names)
    if total > MAX_SNAPSHOT_BYTES:
        raise ValueError("Pages snapshot exceeds the deployment size budget")
    catalog, catalog_bytes = _load_entry(target, upgraded["catalog"], "catalog")
    if "overview" not in catalog or catalog_bytes + len(_json_bytes(upgraded)) > 512 * 1024:
        raise ValueError("Pages homepage must have a verified summary below 512 KiB")
    source_current, _ = _read_json(source / "manifest.json", max_bytes=1024 * 1024)
    if source_current != manifest:
        raise ValueError("Source snapshot changed during Pages staging")
    _validate_contents(target, upgraded)
    retained = None if single_version else manifest if upgraded != manifest else previous
    if retained is not None:
        _atomic_write(target / "previous-manifest.json", _json_bytes(retained))
    destination = target / "manifest.json"
    from app.services.snapshot_bootstrap import write_snapshot_bootstrap
    write_snapshot_bootstrap(target, upgraded)
    _atomic_write(destination, _json_bytes(upgraded))
    if single_version:
        # The new manifest is active only after its complete asset set validates.
        # Prune stale content-addressed files afterwards so a failed upgrade never
        # removes files referenced by the previous manifest.
        for path in target.iterdir():
            if path.name == "previous-manifest.json" or (
                path.name not in retained_names and _CONTENT_ASSET.fullmatch(path.name)
            ):
                if path.is_file() or path.is_symlink():
                    path.unlink()
    return upgraded


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--expected-revision", default="")
    parser.add_argument('--single-version',action='store_true',help='Keep one fully verified site version; source Git history remains the rollback point')
    args = parser.parse_args()
    manifest = prepare_snapshot(args.source, args.target, expected_revision=args.expected_revision,single_version=args.single_version)
    print(f"Validated {manifest['paper_count']} papers; revision {manifest['revision']}")
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as stream:
            stream.write(f"revision={manifest['revision']}\n")


if __name__ == "__main__":
    main()

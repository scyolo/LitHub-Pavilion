import gzip
import json

from app.services.snapshot import export_snapshot, validate_snapshot
from app.services.snapshot_reader import (
    build_reader_assets,
    load_reader_descriptor,
    reader_entries,
)


def test_paged_reader_is_revision_bound_and_carries_ranking_metadata(
    session_factory, api_catalog, tmp_path
):
    manifest = export_snapshot(session_factory, tmp_path)
    pointer = build_reader_assets(tmp_path, manifest, version=6)
    assert pointer["version"] == 6 and "index" in pointer
    descriptor = load_reader_descriptor(tmp_path, {"reader": pointer})
    assert descriptor["version"] == 5
    assert descriptor["search"]["version"] == 3
    assert descriptor["search"]["bucket_chars"] == 3
    ranking = descriptor["ranking"]
    assert sum(part["count"] for part in ranking["parts"]) == manifest["paper_count"]
    ids = []
    for part in ranking["parts"]:
        previous = 0
        for row in json.loads(gzip.decompress((tmp_path / part["path"]).read_bytes())):
            assert len(row) == 9 and row[0] > 0
            previous += row[0]
            assert 0 <= row[1] < len(ranking["venues"])
            ids.append(previous)
        assert previous == part["max_id"]
    expected = sorted(
        p["id"]
        for part in manifest["chunks"]
        for p in json.loads(gzip.decompress((tmp_path / part["path"]).read_bytes()) if part["path"].endswith('.gz') else (tmp_path / part["path"]).read_bytes())
    )
    assert sorted(ids) == expected
    entries = reader_entries({"reader": pointer}, tmp_path)
    assert all(part in entries for part in ranking["parts"])
    for parts in descriptor["search"]["terms"].values():
        for part in parts:
            for row in json.loads(
                gzip.decompress((tmp_path / part["path"]).read_bytes())
            ):
                assert len(row) == 5
                assert all(type(pos) is int and pos >= 0 for pos in row[4])
    validate_snapshot(tmp_path)


def test_small_card_pages_do_not_transfer_256_unrelated_papers(session_factory, api_catalog, tmp_path):
    from app.services.snapshot import _json_bytes, _write_content

    original = export_snapshot(session_factory, tmp_path)
    chunk_bytes = (tmp_path / original['chunks'][0]['path']).read_bytes()
    base = json.loads(gzip.decompress(chunk_bytes) if original['chunks'][0]['path'].endswith('.gz') else chunk_bytes)[0]
    rows = [{**base, 'id': index + 1, 'title': f'Indexed paper {index}'} for index in range(260)]
    entry = {**_write_content(tmp_path, 'papers', _json_bytes(rows)), 'count': len(rows)}
    manifest = {**original, 'paper_count': len(rows), 'chunks': [entry]}
    pointer = build_reader_assets(tmp_path, manifest, version=6)
    descriptor = load_reader_descriptor(tmp_path, {'reader': pointer})
    assert descriptor['browse_chunk_size'] == 128
    assert [part['count'] for part in descriptor['browse']] == [128, 128, 4]

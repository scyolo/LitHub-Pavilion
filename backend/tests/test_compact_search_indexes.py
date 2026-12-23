"""Compact cold-search assets retain old row semantics and source IDs."""
import json

import pytest

from app.services.snapshot import _json_bytes, _write_content
from app.services.snapshot_ranking import build_ranking_assets
from app.services.snapshot_search import build_search_assets
from app.services.snapshot_search_metadata import column_groups, emit_column_groups


@pytest.fixture()
def corpus(tmp_path):
    papers = [
        {"id": 11, "title": "Learning model", "abstract": "Learning model", "venue": "A", "year": 2024,
         "publication_date": "2024-03-04", "created_at": "2024-03-05T00:00:00Z", "citation_count": 7,
         "directions": ["llm", "agent"], "pdf_status": "closed", "oa_url": None},
        {"id": 23, "title": "Other model", "abstract": "", "venue": "B", "year": 2023,
         "publication_date": None, "created_at": "2024-03-05T00:00:00Z", "citation_count": 1,
         "directions": ["llm"], "pdf_status": "pending", "oa_url": "https://example.org/open"},
    ]
    from app.services.snapshot_reader import FIELDS
    papers=[{**{field:None for field in FIELDS},**paper} for paper in papers]
    entry = {**_write_content(tmp_path, "papers", _json_bytes(papers)), "count": len(papers)}
    return {"paper_count": len(papers), "chunks": [entry]}


def collector():
    payloads = {}

    def emit(prefix, raw, count):
        import hashlib

        digest = hashlib.sha256(raw).hexdigest()
        path = f"{prefix}-{digest}.json.gz"
        payloads[path] = raw
        return {"path": path, "sha256": digest, "count": count}

    return emit, payloads


def decode_postings(groups):
    rows = []
    for token, deltas, frequencies, lengths, positions in groups:
        pid = 0
        for delta, frequency, length, offsets in zip(deltas, frequencies, lengths, positions, strict=True):
            pid += delta
            rows.append([token, pid, frequency, length, offsets])
    return rows


def decode_rank(columns):
    rows, pid = [], 0
    for row in zip(*columns, strict=True):
        pid += row[0]
        rows.append([pid, *row[1:]])
    return rows


def test_old_ranking_bytes_and_columnar_ranking_decode_identically(corpus, tmp_path):
    old_emit, old_files = collector()
    old = build_ranking_assets(tmp_path, corpus, old_emit)
    expected = [[11, 0, 2024, 1, 0, 7, [0, 1], 0, 0], [12, 1, 2023, 0, 0, 1, [1], 1, 1]]
    assert old["version"] == 1
    assert old["venues"] == ["A", "B"]
    assert old["directions"] == ["agent", "llm"]
    assert old_files[old["parts"][0]["path"]] == _json_bytes(expected)
    new_emit, new_files = collector()
    new = build_ranking_assets(tmp_path, corpus, new_emit, version=2)
    assert new["version"] == 2
    for key in ("venues", "directions", "pdf_statuses"):
        assert old[key] == new[key]
    columns = json.loads(new_files[new["parts"][0]["path"]])
    assert len(columns) == 9
    assert decode_rank(columns) == [[11, *expected[0][1:]], [23, *expected[1][1:]]]
    assert new["parts"][0]["count"] == 2


def test_compact_postings_and_candidate_metadata_preserve_full_old_rows(corpus, tmp_path):
    emit, files = collector()
    ranking = build_ranking_assets(tmp_path, corpus, emit, version=2)
    old = build_search_assets(tmp_path, corpus, emit, version=4)
    new = build_search_assets(tmp_path, corpus, emit, version=5, ranking=ranking)
    old_rows = sorted(row for parts in old["terms"].values() for entry in parts
                      for row in json.loads(files[entry["path"]]))
    assert old_rows == [["learn", 11, 9, 4, [0]], ["model", 11, 9, 4, [1]],
                        ["model", 23, 8, 2, [1]], ["other", 23, 8, 2, [0]]]
    compact = sorted(row for parts in new["terms"].values() for entry in parts
                     for row in decode_postings(json.loads(files[entry["path"]])))
    assert compact == old_rows
    assert old["titles"] == new["titles"]
    from test_compact_vocabulary import decoded
    assert [row for entry in old['vocabulary'] for row in json.loads(files[entry['path']])] == decoded(
        [files[entry['path']] for entry in new['vocabulary']])
    assert old["average_length"] == new["average_length"]
    global_rows = {row[0]: row for entry in ranking["parts"]
                   for row in decode_rank(json.loads(files[entry["path"]]))}
    companions = {}
    for parts in new["metadata"]["terms"].values():
        for entry in parts:
            groups = json.loads(files[entry["path"]])
            assert len(groups) == entry["count"]
            for token, columns in groups:
                companions.setdefault(token, []).extend(decode_rank(columns))
    for token, rows in companions.items():
        assert [row[0] for row in rows] == [row[1] for row in old_rows if row[0] == token]
        assert all(row == global_rows[row[0]] for row in rows)
    assert companions["learn"][0][0] == 11
    assert len(companions["learn"]) == 1  # no unrelated global metadata


def test_old_search_formats_keep_raw_rows_and_have_no_candidate_metadata(corpus, tmp_path):
    emit, files = collector()
    for version in (1, 2, 3, 4):
        result = build_search_assets(tmp_path, corpus, emit, version=version)
        assert "metadata" not in result
        rows = sorted(row for parts in result["terms"].values() for entry in parts
                      for row in json.loads(files[entry["path"]]))
        expected = [["learn", 11, 9, 4, [0]], ["model", 11, 9, 4, [1]],
                    ["model", 23, 8, 2, [1]], ["other", 23, 8, 2, [0]]]
        if version < 3:
            expected = [row[:4] for row in expected]
        assert rows == expected


def test_split_token_groups_restart_ids_and_respect_size_budget():
    records = [("term", i * 100, 8, 50, [0, 5]) for i in range(1, 41)]
    groups = list(column_groups(records, 4, _json_bytes, 150))
    assert len(groups) > 1
    emit, files = collector()
    parts = emit_column_groups(groups, "search", emit, _json_bytes, 150)
    assert all(len(raw) <= 150 for raw in files.values())
    decoded = [row for part in parts for row in decode_postings(json.loads(files[part["path"]]))]
    assert decoded == [list(row) for row in records]


def test_companion_rejects_dictionary_mismatch_before_emitting(corpus, tmp_path):
    emit, _ = collector()
    ranking = build_ranking_assets(tmp_path, corpus, emit, version=2)
    with pytest.raises(ValueError, match="dictionaries"):
        build_search_assets(tmp_path, corpus, emit, version=5, ranking={**ranking, "venues": ["B", "A"]})


def decode_sparse_postings(groups, doc_lengths):
    rows = []
    for token, id_deltas, freqs, title_idx_deltas, title_pos in groups:
        title_map = {}
        idx = -1
        for delta, pos in zip(title_idx_deltas, title_pos, strict=True):
            idx += delta
            title_map[idx] = [pos] if isinstance(pos, int) else pos
        pid = 0
        for i, (delta, freq) in enumerate(zip(id_deltas, freqs, strict=True)):
            pid += delta
            rows.append([token, pid, freq, doc_lengths[pid], title_map.get(i, [])])
    return rows


def test_ranking_v3_and_sparse_search_v6_preserve_exact_rows_and_exclude_direct_duplicates(corpus, tmp_path):
    from app.services.snapshot_descriptor import decode_lookup_v2_descriptor, detach_search_lookup

    emit, files = collector()
    old = build_search_assets(tmp_path, corpus, emit, version=4)
    old_rows = sorted(row for parts in old["terms"].values() for entry in parts
                      for row in json.loads(files[entry["path"]]))

    doc_lengths = {}
    v6 = build_search_assets(tmp_path, corpus, emit, version=6, doc_lengths_out=doc_lengths, min_direct_df=2)
    assert "metadata" not in v6
    assert "hints" not in v6
    assert set(v6["direct"]) == {"model"}
    bucket_tokens = {
        group[0]
        for parts in v6["terms"].values()
        for entry in parts
        for group in json.loads(files[entry["path"]])
    }
    assert "model" not in bucket_tokens
    r3 = build_ranking_assets(tmp_path, corpus, emit, version=3, doc_lengths=doc_lengths)
    assert r3["version"] == 3
    cols = json.loads(files[r3["parts"][0]["path"]])
    assert len(cols) == 9
    assert cols[6] == [3, 2]  # bitmask for ["agent", "llm"] -> 0b11 and 0b10
    assert cols[7] == [0, 3]  # (pdf_idx << 1) | access
    assert cols[8] == [doc_lengths[11], doc_lengths[23]]

    reconstructed = []
    for parts in [*v6["terms"].values(), *v6["direct"].values()]:
        for entry in parts:
            reconstructed.extend(decode_sparse_postings(json.loads(files[entry["path"]]), doc_lengths))
    assert sorted(reconstructed) == old_rows

    detached = detach_search_lookup({"version": 11, "paper_count": 2, "search": v6}, corpus, emit)
    lookup = detached["search"]["lookup"]
    assert lookup["version"] == 2
    assert detached["search"]["terms"] == {} and detached["search"]["titles"] == {}
    decoded = decode_lookup_v2_descriptor(files[lookup["index"]["path"]], lookup["index"], 2)
    assert decoded["direct"] == v6["direct"]
    assert decoded["terms"] == v6["terms"]
    assert decoded["titles"] == v6["titles"]

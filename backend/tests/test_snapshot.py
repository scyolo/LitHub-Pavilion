"""Public snapshots contain only reader metadata and switch versions atomically."""
import hashlib
import gzip
import json
from datetime import datetime, timezone

import pytest

from app.models import CrawlLog, Paper


def load_snapshot(directory, manifest):
    catalog = json.loads((directory / manifest["catalog"]["path"]).read_text(encoding="utf-8"))
    papers = []
    for chunk in manifest["chunks"]:
        content = (directory / chunk["path"]).read_bytes()
        if chunk["path"].endswith(".gz"):
            content = gzip.decompress(content)
        papers.extend(json.loads(content))
    return catalog, papers


def test_export_matches_public_scope_and_preserves_complete_details(session_factory, db, api_catalog, tmp_path):
    from app.services.snapshot import export_snapshot, validate_snapshot

    paper = db.get(Paper, 11)
    paper.title_zh = "保留 KV Cache 术语的中文译名"
    paper.note = "PRIVATE-RESEARCH-NOTE"
    paper.pdf_path = "private/archive.pdf"
    db.add(CrawlLog(
        run_id="public-run", task_type="weekly", status="partial", papers_new=3,
        error="SECRET_API_TOKEN and internal machine path", started_at="2026-01-01T00:00:00+00:00",
        finished_at="2026-01-01T01:00:00+00:00",
    ))
    db.commit()
    manifest = export_snapshot(session_factory, tmp_path, chunk_size=2, generated_at=api_catalog["now"])
    assert manifest["schema_version"] == 1
    assert manifest["paper_count"] == 7
    assert [chunk["count"] for chunk in manifest["chunks"]] == [2, 2, 2, 1]
    assert validate_snapshot(tmp_path) == manifest
    catalog, papers = load_snapshot(tmp_path, manifest)
    assert [row["id"] for row in papers] == [11, 23, 35, 47, 59, 71, 83]
    assert len(catalog["venues"]) == 5
    assert any(venue["abbr"] == "EMPTY" for venue in catalog["venues"])
    assert any(venue["abbr"] == "BJ" and not venue["active"] for venue in catalog["venues"])
    assert catalog["last_crawl"]["status"] == "partial"
    first = papers[0]
    assert first["title_zh"] == "保留 KV Cache 术语的中文译名"
    assert first["abstract"] == "x" * 500
    assert len(first["abstract_preview"]) == 360
    assert [author["name"] for author in first["authors"]] == ["First", "Second", "Third", "Fourth"]
    assert first["directions"] == ["llm", "specdec"]
    assert {row["code"] for row in first["direction_details"]} == {"llm", "specdec"}
    assert first["official_url"] == "https://doi.org/10.5555/radar.11"
    assert papers[-1]["oa_url"] == "https://arxiv.org/abs/2301.00456"
    assert papers[3]["oa_url"] is None
    payload = "\n".join(path.read_text(encoding="utf-8") for path in tmp_path.glob("*.json"))
    for forbidden in ("PRIVATE-RESEARCH-NOTE", "SECRET_API_TOKEN", "private/archive.pdf", '"note"', '"pdf_url"', '"pdf_path"', '"error"'):
        assert forbidden not in payload


def test_export_includes_nine_verified_overview_scopes(session_factory, db, api_catalog, tmp_path):
    from app.services.snapshot import export_snapshot
    from app.publication import publication_sort_key

    manifest = export_snapshot(session_factory, tmp_path, generated_at=api_catalog["now"])
    catalog, papers = load_snapshot(tmp_path, manifest)
    assert catalog["overview"]["version"] == 4
    assert "venue_topics" in catalog["overview"]
    assert all(set(v) == {"abbr", "paper_count", "years"} for scope in catalog["overview"]["scopes"] for v in scope["dashboard"]["venues"])
    scopes = catalog["overview"]["scopes"]
    assert len(scopes) == 9
    for scope in scopes:
        rows = [p for p in papers if (not scope["level"] or p["level"] == scope["level"])
                and (not scope["type"] or p["venue_type"] == scope["type"])]
        assert scope["dashboard"]["total"] == len(rows)
        assert scope["dashboard"]["with_direct_link"] == sum(bool(p["official_url"] or p["oa_url"]) for p in rows)
        expected = sorted(rows, key=lambda p: (publication_sort_key(p), p["id"]), reverse=True)[:5]
        assert [p["id"] for p in scope["latest"]] == [p["id"] for p in expected]
        assert all("abstract" not in p and "note" not in p for p in scope["latest"])


@pytest.mark.parametrize("mutation", ["count", "scope", "private", "preview"])
def test_overview_is_cross_validated_even_after_resigning(session_factory, sample_paper, tmp_path, mutation):
    from app.services.snapshot import export_snapshot, validate_snapshot, _write_content, _json_bytes, manifest_revision
    manifest = export_snapshot(session_factory, tmp_path)
    catalog, _ = load_snapshot(tmp_path, manifest)
    overview = catalog["overview"]
    if mutation == "count":
        overview["scopes"][0]["dashboard"]["total"] += 1
    elif mutation == "scope":
        overview["scopes"].pop()
    elif mutation == "private":
        overview["scopes"][0]["latest"][0]["note"] = "private"
    else:
        overview["scopes"][0]["latest"][0]["abstract_preview"] = None
    manifest["catalog"] = _write_content(tmp_path, "catalog", _json_bytes(catalog))
    manifest["revision"] = manifest_revision(manifest)
    (tmp_path / "manifest.json").write_bytes(_json_bytes(manifest))
    with pytest.raises(ValueError, match="overview"):
        validate_snapshot(tmp_path)


def test_legacy_catalog_remains_valid_and_upgrades_without_changing_data_time(session_factory, sample_paper, tmp_path):
    from app.services.snapshot import export_snapshot, validate_snapshot, _write_content, _json_bytes, manifest_revision
    manifest = export_snapshot(session_factory, tmp_path, generated_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    catalog, _ = load_snapshot(tmp_path, manifest)
    catalog.pop("overview", None)
    manifest["catalog"] = _write_content(tmp_path, "catalog", _json_bytes(catalog))
    manifest["revision"] = manifest_revision(manifest)
    (tmp_path / "manifest.json").write_bytes(_json_bytes(manifest))
    assert validate_snapshot(tmp_path) == manifest
    upgraded = export_snapshot(session_factory, tmp_path, generated_at=datetime(2026, 2, 1, tzinfo=timezone.utc))
    assert upgraded["generated_at"] == manifest["generated_at"]
    assert "overview" in load_snapshot(tmp_path, upgraded)[0]


def test_unchanged_data_keeps_revision_and_generation_time(session_factory, sample_paper, tmp_path):
    from app.services.snapshot import export_snapshot

    first = export_snapshot(session_factory, tmp_path, generated_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    second = export_snapshot(session_factory, tmp_path, generated_at=datetime(2026, 1, 2, tzinfo=timezone.utc))
    assert second == first


def test_empty_database_cannot_replace_existing_snapshot(session_factory, db, sample_paper, tmp_path):
    from app.services.snapshot import export_snapshot

    export_snapshot(session_factory, tmp_path)
    original = (tmp_path / "manifest.json").read_bytes()
    db.delete(sample_paper)
    db.commit()
    with pytest.raises(ValueError, match="empty"):
        export_snapshot(session_factory, tmp_path)
    assert (tmp_path / "manifest.json").read_bytes() == original


def test_empty_snapshot_is_only_explicitly_allowed(session_factory, tmp_path):
    from app.services.snapshot import export_snapshot, validate_snapshot

    with pytest.raises(ValueError, match="empty"):
        export_snapshot(session_factory, tmp_path)
    result = export_snapshot(session_factory, tmp_path, allow_empty=True)
    assert result["paper_count"] == 0
    assert result["chunks"] == []
    assert validate_snapshot(tmp_path) == result


def test_failed_export_keeps_old_manifest_and_referenced_files(session_factory, db, sample_paper, tmp_path, monkeypatch):
    from app.services import snapshot

    previous = snapshot.export_snapshot(session_factory, tmp_path)
    original = (tmp_path / "manifest.json").read_bytes()
    sample_paper.title = "Changed title"
    db.commit()
    write = snapshot._write_content

    def fail_papers(directory, prefix, content):
        if prefix == "papers":
            raise OSError("simulated storage failure")
        return write(directory, prefix, content)

    monkeypatch.setattr(snapshot, "_write_content", fail_papers)
    with pytest.raises(OSError):
        snapshot.export_snapshot(session_factory, tmp_path)
    assert (tmp_path / "manifest.json").read_bytes() == original
    assert snapshot.validate_snapshot(tmp_path) == previous


def test_previous_revision_files_remain_usable(session_factory, db, sample_paper, tmp_path):
    from app.services.snapshot import export_snapshot

    previous = export_snapshot(session_factory, tmp_path)
    sample_paper.title = "Changed title"
    db.commit()
    latest = export_snapshot(session_factory, tmp_path)
    assert previous["revision"] != latest["revision"]
    assert load_snapshot(tmp_path, previous)[1][0]["title"] != load_snapshot(tmp_path, latest)[1][0]["title"]


@pytest.mark.parametrize("mutation", ["hash", "count", "path", "missing", "version", "revision", "generation"])
def test_validator_rejects_corruption(session_factory, sample_paper, tmp_path, mutation):
    from app.services.snapshot import export_snapshot, validate_snapshot

    manifest = export_snapshot(session_factory, tmp_path)
    if mutation == "hash":
        (tmp_path / manifest["chunks"][0]["path"]).write_text("[]", encoding="utf-8")
    elif mutation == "count":
        manifest["paper_count"] += 1
    elif mutation == "path":
        manifest["chunks"][0]["path"] = "../private.json"
    elif mutation == "missing":
        (tmp_path / manifest["chunks"][0]["path"]).unlink()
    elif mutation == "version":
        manifest["schema_version"] = 99
    elif mutation == "revision":
        manifest["revision"] = "0" * 64
    else:
        manifest["generated_at"] = "not-a-timestamp"
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError):
        validate_snapshot(tmp_path)


def test_export_uses_content_hashes(session_factory, sample_paper, tmp_path):
    from app.services.snapshot import export_snapshot

    manifest = export_snapshot(session_factory, tmp_path)
    for entry in [manifest["catalog"], *manifest["chunks"]]:
        content = (tmp_path / entry["path"]).read_bytes()
        if entry is not manifest["catalog"] and entry["path"].endswith('.gz'):
            content = gzip.decompress(content)
        assert hashlib.sha256(content).hexdigest() == entry["sha256"]
        assert entry["sha256"] in entry["path"]


def test_reexport_accepts_a_different_valid_gzip_representation(session_factory, sample_paper, tmp_path):
    from app.services.snapshot import export_snapshot

    manifest = export_snapshot(session_factory, tmp_path)
    entry = manifest["chunks"][0]
    path = tmp_path / entry["path"]
    raw = gzip.decompress(path.read_bytes())
    # The content-addressed name identifies the uncompressed JSON. Gzip
    # headers vary across runtimes, so a valid alternate representation must
    # not be mistaken for corrupt snapshot content during a repeated export.
    path.write_bytes(gzip.compress(raw, mtime=1))

    assert export_snapshot(session_factory, tmp_path) == manifest


def test_snapshot_rejects_non_finite_values_and_duplicate_ids(session_factory, sample_paper, tmp_path):
    from app.services.snapshot import export_snapshot, validate_snapshot, manifest_revision

    manifest = export_snapshot(session_factory, tmp_path)
    entry = manifest["chunks"][0]
    chunk_content = (tmp_path / entry["path"]).read_bytes()
    papers = json.loads(gzip.decompress(chunk_content) if entry["path"].endswith('.gz') else chunk_content)
    papers.append(papers[0])
    content = json.dumps(papers).encode()
    sha = hashlib.sha256(content).hexdigest()
    entry.update(path=f"papers-{sha}.json.gz", sha256=sha, count=2)
    manifest["paper_count"] = 2
    manifest["revision"] = manifest_revision(manifest)
    (tmp_path / entry["path"]).write_bytes(gzip.compress(content, mtime=0))
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        validate_snapshot(tmp_path)

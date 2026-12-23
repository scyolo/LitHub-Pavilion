import gzip
import hashlib
import json
import pytest

from app.services.snapshot_reader import FIELDS, build_reader_assets, load_reader_descriptor


def test_export_refreshes_bootstrap_and_binds_explorer_index_to_current_papers(session_factory, api_catalog, db, tmp_path):
    from app.models import Paper
    from app.publication import publication_sort_key
    from app.services.snapshot import export_snapshot

    def check():
        manifest = export_snapshot(session_factory, tmp_path, chunk_size=2)
        bootstrap = json.loads(gzip.decompress((tmp_path / 'bootstrap.json.gz').read_bytes()))
        assert bootstrap['manifest'] == manifest
        catalog = json.loads(bootstrap['catalog_text'])
        assert hashlib.sha256(bootstrap['reader_text'].encode()).hexdigest() == catalog['reader']['index']['sha256']
        descriptor = load_reader_descriptor(tmp_path, catalog)
        papers = []
        for chunk in manifest['chunks']:
            raw = (tmp_path / chunk['path']).read_bytes()
            papers.extend(json.loads(gzip.decompress(raw) if chunk['path'].endswith('.gz') else raw))
        for page in descriptor['publication_pages']:
            matching = [p for p in papers if ('level' not in page or p['level'] == page['level'])
                        and ('type' not in page or p['venue_type'] == page['type'])
                        and ('direction' not in page or page['direction'] in p['directions'])]
            matching.sort(key=lambda p: (publication_sort_key(p), p['id']), reverse=True)
            assert page['total'] == len(matching)
            assert page['ids'] == [p['id'] for p in matching][:50 if ('level' in page or 'direction' in page) else 100]
        return manifest

    first = check()
    db.query(Paper).first().publication_date = '2099-01-01'
    db.commit()
    assert first['revision'] != check()['revision']


def test_validates_existing_v10_without_publication_order(session_factory, sample_paper, tmp_path):
    from app.services.snapshot import _json_bytes, _write_content, export_snapshot, manifest_revision, validate_snapshot

    manifest = export_snapshot(session_factory, tmp_path)
    catalog = json.loads((tmp_path / manifest['catalog']['path']).read_bytes())
    catalog['reader'] = build_reader_assets(tmp_path, manifest, version=10)
    manifest['catalog'] = _write_content(tmp_path, 'catalog', _json_bytes(catalog))
    manifest['revision'] = manifest_revision(manifest)
    (tmp_path / 'manifest.json').write_bytes(_json_bytes(manifest))
    assert 'publication_pages' not in load_reader_descriptor(tmp_path, catalog)
    assert validate_snapshot(tmp_path) == manifest


def test_reader_preserves_titles_links_and_exact_details(session_factory, api_catalog, tmp_path):
    from app.services.snapshot import export_snapshot

    manifest = export_snapshot(session_factory, tmp_path, chunk_size=2)
    index = build_reader_assets(tmp_path, manifest)
    assert index["paper_count"] == manifest["paper_count"]
    assert sum(entry["count"] for entry in index["browse"]) == manifest["paper_count"]
    expected = []
    for source, detail in zip(manifest["chunks"], index["details"], strict=True):
        raw = gzip.decompress((tmp_path / detail["path"]).read_bytes())
        source_raw = (tmp_path / source["path"]).read_bytes()
        assert raw == (gzip.decompress(source_raw) if source["path"].endswith('.gz') else source_raw)
        assert hashlib.sha256(raw).hexdigest() == detail["sha256"]
        rows = json.loads(raw)
        assert detail["min_id"] == min(row["id"] for row in rows)
        assert detail["max_id"] == max(row["id"] for row in rows)
        expected.extend([[row[field] for field in FIELDS] for row in rows])
    actual = []
    for entry in index["browse"]:
        raw = gzip.decompress((tmp_path / entry["path"]).read_bytes())
        assert hashlib.sha256(raw).hexdigest() == entry["sha256"]
        actual.extend(json.loads(raw))
    assert actual == expected
    assert build_reader_assets(tmp_path, manifest) == index


@pytest.mark.parametrize("kind", ["browse", "details", "terms", "titles"])
def test_reader_rejects_corrupt_assets(session_factory, sample_paper, tmp_path, kind):
    from app.services.snapshot import export_snapshot, validate_snapshot

    manifest = export_snapshot(session_factory, tmp_path)
    catalog = json.loads((tmp_path / manifest["catalog"]["path"] ).read_bytes())
    reader = load_reader_descriptor(tmp_path, catalog)
    if kind in ('browse', 'details'):
        entries = reader[kind]
    elif reader['search'].get('lookup'):
        from app.services.snapshot_descriptor import decode_lookup_descriptor, decode_lookup_v2_descriptor
        from app.services.snapshot_reader import read_compressed_asset

        entries = []
        lookup = reader['search']['lookup']
        if lookup.get('version') == 2:
            entry = lookup['index']
            _, raw = read_compressed_asset(tmp_path, entry)
            value = decode_lookup_v2_descriptor(raw, entry, manifest['paper_count'])
            entries.extend(part for parts in value[kind].values() for part in parts)
        else:
            for prefix, entry in lookup['parts'].items():
                _, raw = read_compressed_asset(tmp_path, entry)
                value = decode_lookup_descriptor(raw, prefix, entry, manifest['paper_count'])
                entries.extend(part for parts in value[kind].values() for part in parts)
    else:
        entries = next(iter(reader['search'][kind].values()))
    (tmp_path / entries[0]["path"]).write_bytes(gzip.compress(b"[]"))
    with pytest.raises(ValueError, match="digest|match"):
        validate_snapshot(tmp_path)
    with pytest.raises(ValueError):
        build_reader_assets(tmp_path, manifest, version=catalog["reader"]["version"])


def test_search_assets_index_abstracts_and_title_identity(session_factory, sample_paper, db, tmp_path):
    from app.services.snapshot import export_snapshot
    from app.services.search_tokens import localized_title_key, normalized_title, stemmer

    sample_paper.title_zh = "面向KV缓存的显存优化"
    db.commit()
    manifest = export_snapshot(session_factory, tmp_path)
    reader = build_reader_assets(tmp_path, manifest)
    titles = [row for parts in reader["search"]["titles"].values() for entry in parts
              for row in json.loads(gzip.decompress((tmp_path / entry["path"]).read_bytes()))]
    assert [normalized_title(sample_paper.title), sample_paper.id] in titles
    assert [localized_title_key(sample_paper.title_zh), sample_paper.id] in titles
    postings = [row for parts in reader["search"]["terms"].values() for entry in parts
                for row in json.loads(gzip.decompress((tmp_path / entry["path"]).read_bytes()))]
    assert any(row[0] == "缓存" and row[1] == sample_paper.id for row in postings)
    assert any(row[0] == "显存" and row[1] == sample_paper.id for row in postings)
    assert [stemmer(word) for word in ["models", "decoding", "relational", "skies", "generously"]] == ["model", "decod", "relat", "ski", "gener"]


def test_detached_reader_is_small_and_validated(session_factory, sample_paper, tmp_path):
    from app.services.snapshot import export_snapshot
    from app.services.snapshot_reader import reader_entries, load_reader_descriptor
    manifest=export_snapshot(session_factory,tmp_path)
    reader=build_reader_assets(tmp_path,manifest,version=4)
    assert reader['version']==4 and len(json.dumps(reader))<400
    catalog={'reader':reader}
    descriptor=load_reader_descriptor(tmp_path,catalog)
    assert descriptor['version']==3 and descriptor['paper_count']==manifest['paper_count']
    paths={e['path'] for e in reader_entries(catalog,tmp_path)}
    assert reader['index']['path'] in paths
    assert any(p.startswith('browse-') for p in paths)
    (tmp_path/reader['index']['path']).write_bytes(gzip.compress(b'{}'))
    with pytest.raises(ValueError,match='digest'):
        load_reader_descriptor(tmp_path,catalog)

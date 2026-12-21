import json
import sqlite3
from pathlib import Path

import pytest

from app.services.chinese_title_import import load_translation_seed, plan_title_import, apply_title_import

SEED = Path(__file__).resolve().parents[2] / "seeds" / "chinese_titles.json"


def database(entry, *, title_zh_column=True):
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE venues (id INTEGER PRIMARY KEY, abbr TEXT NOT NULL)")
    connection.execute("INSERT INTO venues VALUES (1, ?)", (entry["venue"],))
    translated = ", title_zh TEXT" if title_zh_column else ""
    connection.execute(
        "CREATE TABLE papers (id INTEGER PRIMARY KEY, title TEXT, year INTEGER, venue_id INTEGER, "
        "official_url TEXT, venue_confirmed INTEGER" + translated + ")"
    )
    connection.execute(
        "INSERT INTO papers (id,title,year,venue_id,official_url,venue_confirmed" +
        (",title_zh" if title_zh_column else "") + ") VALUES (319215,?,?,?,?,1" +
        (",NULL" if title_zh_column else "") + ")",
        (entry["title"], entry["year"], 1, entry["official_url"]),
    )
    connection.commit()
    return connection


def test_seed_is_bounded_identity_bound_and_preserves_domain_terms():
    seed = load_translation_seed(SEED)
    assert len(seed["entries"]) == 358
    assert len({entry["paper_id"] for entry in seed["entries"]}) == len(seed["entries"])
    assert all(entry["title"] and entry["official_url"] and entry["source_url"] for entry in seed["entries"])
    paged = next(entry for entry in seed["entries"] if entry["paper_id"] == 319215)
    assert "PagedAttention" in paged["title_zh"]
    assert "KV Cache" in next(entry["title_zh"] for entry in seed["entries"] if entry["paper_id"] == 96445)
    corrections = {entry["paper_id"]: entry for entry in seed["entries"]}
    assert corrections[77000]["title"].startswith("CIRI:")
    assert corrections[77000]["title_zh"].startswith("CIRI：")
    assert corrections[77570]["title"].startswith("BUS:")
    assert corrections[77570]["title_zh"].startswith("BUS：")
    assert corrections[315271]["title_zh"] == "一般图上的统一内容无关领导者选举"
    assert corrections[437932]["title_zh"] == "占据网络引导的自主机器人肾部分切除术"
    assert corrections[37460]["title_zh"] == "基于潜在取值与删失反馈的阈值学习"
    assert corrections[217056]["title_zh"] == "删失条件下的加权神经网络与加权最小二乘估计"
    assert corrections[437939]["title_zh"] == "面向上肢康复的自交互式按需辅助控制"
    upper_limb_ids = (195860, 195711, 190094, 232165, 190182, 154734, 233835,
                      234019, 368766, 189984, 155042, 126220, 328971, 233004,
                      232433, 193231, 192715, 185649, 154379, 154098, 153755,
                      124415, 328710)
    assert all("上肢" in corrections[paper_id]["title_zh"] for paper_id in upper_limb_ids)
    assert not any("上林布" in entry["title_zh"] for entry in seed["entries"])


def test_seed_loader_rejects_duplicate_ids_and_unreviewable_urls(tmp_path):
    seed = load_translation_seed(SEED)
    duplicate = json.loads(json.dumps(seed, ensure_ascii=False))
    duplicate["entries"].append(duplicate["entries"][0])
    path = tmp_path / "duplicate.json"
    path.write_text(json.dumps(duplicate, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="unique"):
        load_translation_seed(path)

    unsafe = json.loads(json.dumps(seed, ensure_ascii=False))
    unsafe["entries"][0]["source_url"] = "javascript:alert(1)"
    path.write_text(json.dumps(unsafe, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="citation URL"):
        load_translation_seed(path)


def test_preview_checks_full_identity_and_performs_no_write():
    entry = load_translation_seed(SEED)["entries"][0]
    connection = database(entry)
    plan = plan_title_import(connection, [entry])
    assert plan == {"updates": [entry["paper_id"]], "unchanged": [], "conflicts": []}
    assert connection.execute("SELECT title_zh FROM papers WHERE id=?", (entry["paper_id"],)).fetchone() == (None,)

    wrong = {**entry, "title": "Different paper with a plausible ID"}
    assert "identity mismatch: title" in plan_title_import(connection, [wrong])["conflicts"][0]["reason"]
    connection.close()


def test_import_is_atomic_idempotent_and_requires_replace_for_existing_translation():
    entry = load_translation_seed(SEED)["entries"][0]
    connection = database(entry)
    connection.execute("BEGIN")
    assert apply_title_import(connection, [entry])["updates"] == [entry["paper_id"]]
    connection.commit()
    assert plan_title_import(connection, [entry])["unchanged"] == [entry["paper_id"]]

    other = {**entry, "title_zh": "另一条中文译名"}
    assert plan_title_import(connection, [other])["conflicts"]
    with pytest.raises(ValueError, match="conflicts"):
        apply_title_import(connection, [other])
    connection.execute("BEGIN")
    assert apply_title_import(connection, [other], replace=True)["updates"] == [entry["paper_id"]]
    connection.commit()
    assert connection.execute("SELECT title_zh FROM papers WHERE id=?", (entry["paper_id"],)).fetchone() == (other["title_zh"],)
    connection.close()


def test_import_requires_schema_migration_before_writing():
    entry = load_translation_seed(SEED)["entries"][0]
    connection = database(entry, title_zh_column=False)
    assert plan_title_import(connection, [entry])["updates"] == [entry["paper_id"]]
    with pytest.raises(ValueError, match="no title_zh column"):
        apply_title_import(connection, [entry])
    connection.close()

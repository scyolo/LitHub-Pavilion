"""Guarded import of reviewed, identity-bound Chinese paper titles."""
import json
import re
import sqlite3
from pathlib import Path

from app.api.serializers import safe_http_url

_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]")
_ENTRY_KEYS = {
    "paper_id", "title", "year", "venue", "official_url", "title_zh",
    "translation_note", "source_url",
}


def load_translation_seed(path: Path) -> dict:
    """Read a small, versioned JSON file that can be reviewed in a normal diff."""
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "policy", "entries"}:
        raise ValueError("Chinese-title seed must contain version, policy and entries")
    if type(value["version"]) is not int or value["version"] != 1:
        raise ValueError("Unsupported Chinese-title seed version")
    if not isinstance(value["policy"], str) or not value["policy"].strip():
        raise ValueError("Chinese-title seed needs a translation policy")
    if not isinstance(value["entries"], list) or len(value["entries"]) > 5000:
        raise ValueError("Chinese-title seed entries are invalid or exceed the import limit")
    seen = set()
    for entry in value["entries"]:
        if not isinstance(entry, dict) or set(entry) != _ENTRY_KEYS:
            raise ValueError("Each Chinese-title entry has an invalid field set")
        if type(entry["paper_id"]) is not int or entry["paper_id"] < 1 or entry["paper_id"] in seen:
            raise ValueError("Paper IDs must be positive, unique integers")
        seen.add(entry["paper_id"])
        if type(entry["year"]) is not int or not 2000 <= entry["year"] <= 2100:
            raise ValueError(f"Invalid year for paper {entry['paper_id']}")
        for key, limit in (("title", 2000), ("venue", 100), ("title_zh", 1000), ("translation_note", 1000)):
            if not isinstance(entry[key], str) or not entry[key].strip() or len(entry[key]) > limit:
                raise ValueError(f"Invalid {key} for paper {entry['paper_id']}")
        if not _CJK.search(entry["title_zh"]):
            raise ValueError(f"Chinese title {entry['paper_id']} must contain Chinese text")
        for key in ("official_url", "source_url"):
            if not isinstance(entry[key], str) or safe_http_url(entry[key]) != entry[key]:
                raise ValueError(f"Invalid citation URL {key} for paper {entry['paper_id']}")
    return value


def plan_title_import(connection: sqlite3.Connection, entries: list[dict], *, replace: bool = False) -> dict:
    """Compare every source identity before any write; ID alone is never enough."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(papers)")}
    required = {"id", "title", "year", "venue_id", "official_url", "venue_confirmed"}
    if not required <= columns:
        raise ValueError("Database papers table is missing required identity fields")
    chinese_title = "title_zh" if "title_zh" in columns else "NULL"
    machine = "title_zh_machine" if "title_zh_machine" in columns else "0"
    plan = {"updates": [], "unchanged": [], "conflicts": []}
    for entry in entries:
        row = connection.execute(
            f"SELECT p.id,p.title,p.year,v.abbr,p.official_url,p.venue_confirmed,{chinese_title},{machine} "
            "FROM papers p JOIN venues v ON v.id=p.venue_id WHERE p.id=?",
            (entry["paper_id"],),
        ).fetchone()
        if row is None:
            plan["conflicts"].append({"paper_id": entry["paper_id"], "reason": "paper ID not found"})
            continue
        identity = (row[1], row[2], row[3], row[4])
        expected = (entry["title"], entry["year"], entry["venue"], entry["official_url"])
        if identity != expected:
            fields = [name for name, actual, wanted in zip(
                ("title", "year", "venue", "official_url"), identity, expected, strict=True
            ) if actual != wanted]
            plan["conflicts"].append({"paper_id": entry["paper_id"], "reason": "identity mismatch: " + ", ".join(fields)})
            continue
        if not row[5]:
            plan["conflicts"].append({"paper_id": entry["paper_id"], "reason": "publication is not confirmed"})
            continue
        if row[7]:
            plan["updates"].append(entry["paper_id"])
        elif row[6] == entry["title_zh"]:
            plan["unchanged"].append(entry["paper_id"])
        elif row[6] and not replace:
            plan["conflicts"].append({"paper_id": entry["paper_id"], "reason": "a different Chinese title already exists; pass --replace to overwrite"})
        else:
            plan["updates"].append(entry["paper_id"])
    return plan


def apply_title_import(connection: sqlite3.Connection, entries: list[dict], *, replace: bool = False) -> dict:
    """Apply a fully validated import in the caller's transaction."""
    if "title_zh" not in {row[1] for row in connection.execute("PRAGMA table_info(papers)")}:
        raise ValueError("Database has no title_zh column; initialize the application schema first")
    plan = plan_title_import(connection, entries, replace=replace)
    if plan["conflicts"]:
        raise ValueError("Chinese-title import has identity or overwrite conflicts")
    by_id = {entry["paper_id"]: entry["title_zh"] for entry in entries}
    columns = {row[1] for row in connection.execute("PRAGMA table_info(papers)")}
    clear_flag = ", title_zh_machine=0" if "title_zh_machine" in columns else ""
    connection.executemany(
        f"UPDATE papers SET title_zh=?{clear_flag} WHERE id=?",
        ((by_id[paper_id], paper_id) for paper_id in plan["updates"]),
    )
    return plan

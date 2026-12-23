"""Compact, revision-bound filtering/sort rows; no titles, abstracts or URLs."""

from datetime import datetime, timezone

from app.publication import publication_sort_key
from app.services.search_tokens import document_length


def _ranking_records(directory, manifest, *, include_doc_length=False, doc_lengths=None):
    from app.services.snapshot import _load_entry

    rows = []
    for entry in manifest["chunks"]:
        papers, _ = _load_entry(directory, entry, "papers")
        for paper in papers:
            try:
                dt = datetime.fromisoformat(
                    (paper["created_at"] or "").replace("Z", "+00:00")
                )
                created = int(
                    dt.replace(tzinfo=dt.tzinfo or timezone.utc).timestamp() * 1000
                )
            except (TypeError, ValueError, OverflowError):
                created = 0
            record = [
                paper["id"],
                paper["venue"],
                paper["year"],
                publication_sort_key(paper),
                created,
                paper["citation_count"] or 0,
                sorted(set(paper["directions"])),
                paper["pdf_status"],
                int(bool(paper["oa_url"])),
            ]
            if include_doc_length:
                length = doc_lengths[paper["id"]] if doc_lengths is not None else document_length(paper)
                if type(length) is not int or length < 0:
                    raise ValueError("Invalid ranking document length")
                record.append(length)
            rows.append(record)
    rows.sort(key=lambda row: row[0])
    venues = sorted({row[1] for row in rows})
    directions = sorted({code for row in rows for code in row[6]})
    statuses = sorted({row[7] for row in rows}, key=lambda value: value or "")
    dictionaries = [
        dict((value, i) for i, value in enumerate(values))
        for values in (
            venues,
            sorted({row[3] for row in rows}),
            sorted({row[4] for row in rows}),
            directions,
            statuses,
        )
    ]
    vi, pi, ci, di, si = dictionaries
    # These are private producer rows; convert in place instead of retaining
    # another full-library list while companion indexes prepare their join.
    for row in rows:
        row[1] = vi[row[1]]
        row[3] = pi[row[3]]
        row[4] = ci[row[4]]
        row[6] = [di[code] for code in row[6]]
        row[7] = si[row[7]]
    return rows, {"venues": venues, "directions": directions, "pdf_statuses": statuses}


def build_ranking_assets(directory, manifest, emit, *, version=1, doc_lengths=None):
    from app.services.snapshot import _json_bytes

    if version not in (1, 2, 3):
        raise ValueError("Unsupported ranking version")
    rows, dictionaries = _ranking_records(
        directory, manifest, include_doc_length=version >= 3, doc_lengths=doc_lengths,
    )
    bitmask = version >= 3 and len(dictionaries["directions"]) <= 30
    parts = []
    # Bound decoded JSON well below 8 MiB, and keep cold-start fanout small.
    for start in range(0, len(rows), 100000):
        source = rows[start : start + 100000]
        encoded, previous = [], 0
        for row in source:
            if version >= 3:
                direction_value = sum(1 << code for code in row[6]) if bitmask else row[6]
                encoded.append(
                    [
                        row[0] - previous,
                        row[1],
                        row[2],
                        row[3],
                        row[4],
                        row[5],
                        direction_value,
                        (row[7] << 1) | row[8],
                        row[9],
                    ]
                )
            else:
                encoded.append(
                    [
                        row[0] - previous,
                        row[1],
                        row[2],
                        row[3],
                        row[4],
                        row[5],
                        row[6],
                        row[7],
                        row[8],
                    ]
                )
            previous = row[0]
        payload = encoded if version == 1 else [list(column) for column in zip(*encoded, strict=True)]
        part = emit("ranking", _json_bytes(payload), len(encoded))
        parts.append({**part, "min_id": source[0][0], "max_id": source[-1][0]})
    return {
        "version": version,
        "parts": parts,
        **dictionaries,
    }

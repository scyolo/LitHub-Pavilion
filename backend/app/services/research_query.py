"""Bounded bilingual research phrase resolution for the existing FTS index.

This is a curated lexical expansion layer, not embedding or vector retrieval.
The same JSON contract is consumed by the static reader.
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache

from app.config import settings
from app.services.query_aliases import ALIASES as TOPIC_ALIASES
from app.services.query_aliases import query_key
from app.services.search_tokens import localized_tokens, stemmer

_CJK_CHAR = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af"
_CJK_RE = re.compile(f"[{_CJK_CHAR}]")
_CJK_CHUNK_RE = re.compile(f"[{_CJK_CHAR}]+")
_ASCII_TOKEN_RE = re.compile(r"[a-z0-9]+")


class ResearchQueryTooComplex(ValueError):
    """The bounded concept expression exceeded its public query budget."""


def normalize_research_text(value: str) -> str:
    """Normalize punctuation and compatibility forms while retaining CJK text."""
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return "".join(char if char.isalnum() or char == "_" else " " for char in normalized)


def _alias_pattern(alias: str) -> re.Pattern[str]:
    key = normalize_research_text(alias).strip()
    body = r"\s+".join(re.escape(part) for part in key.split())
    # English aliases have ASCII token boundaries; CJK may be adjacent to an
    # acronym in natural mixed-language input (for example, "LLM推理").
    prefix = r"(?<![a-z0-9])" if key and key[0].isascii() and key[0].isalnum() else ""
    suffix = r"(?![a-z0-9])" if key and key[-1].isascii() and key[-1].isalnum() else ""
    return re.compile(prefix + body + suffix, re.IGNORECASE)


def _stop_pattern(phrase: str) -> re.Pattern[str]:
    key = normalize_research_text(phrase).strip()
    cjk_chars = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af"
    if len(key) == 1 and _CJK_RE.fullmatch(key):
        return re.compile(f"(?<![{cjk_chars}]){re.escape(key)}(?![{cjk_chars}])", re.IGNORECASE)
    return _alias_pattern(phrase)


@lru_cache(maxsize=1)
def _contract():
    path = settings.seeds_dir / "research_concepts.json"
    try:
        data = json.loads(path.read_text("utf8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError("研究方向词典无法读取") from error
    if (data.get("version") != 1 or not isinstance(data.get("concepts"), list)
            or not 1 <= data.get("max_groups", 0) <= 32
            or not 1 <= data.get("max_alternatives", 0) <= 128
            or not isinstance(data.get("stop_phrases"), list)):
        raise RuntimeError("研究方向词典格式无效")
    return data


@lru_cache(maxsize=1)
def _compiled_aliases():
    compiled = []
    concepts = {}
    for concept in _contract()["concepts"]:
        code = concept.get("id")
        label = concept.get("label")
        groups = concept.get("groups")
        aliases = concept.get("aliases")
        if (not isinstance(code, str) or not code or not isinstance(label, str)
                or not isinstance(groups, list) or not groups or not isinstance(aliases, list)):
            raise RuntimeError("研究方向词典中的概念格式无效")
        normalized_groups = []
        for group in groups:
            if not isinstance(group, list) or not group:
                raise RuntimeError(f"研究方向词典概念 {code} 缺少检索词组")
            alternatives = []
            for value in group:
                if not isinstance(value, str) or not normalize_research_text(value).strip():
                    raise RuntimeError(f"研究方向词典概念 {code} 含无效检索词")
                if value not in alternatives:
                    alternatives.append(value)
            normalized_groups.append(alternatives)
        concepts[code] = {"id": code, "label": label, "groups": normalized_groups}
        for alias in aliases:
            if isinstance(alias, str) and normalize_research_text(alias).strip():
                compiled.append((_alias_pattern(alias), normalize_research_text(alias), code))
    # Longest phrase wins when aliases overlap. Stable ordering keeps output
    # deterministic across Python and the browser reader.
    compiled.sort(key=lambda row: (-len(row[1]), row[1], row[2]))
    stops = []
    for phrase in _contract()["stop_phrases"]:
        if isinstance(phrase, str) and normalize_research_text(phrase).strip():
            stops.append((_stop_pattern(phrase), normalize_research_text(phrase)))
    stops.sort(key=lambda row: (-len(row[1]), row[1]))
    return compiled, concepts, stops


def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(start < prior_end and prior_start < end for prior_start, prior_end in spans)


def _find_concepts(text: str):
    aliases, concepts, _ = _compiled_aliases()
    candidates: dict[tuple[int, int], set[str]] = {}
    for pattern, _key, code in aliases:
        for match in pattern.finditer(text):
            candidates.setdefault(match.span(), set()).add(code)
    ordered = sorted(candidates, key=lambda span: (span[0], -(span[1] - span[0]), span[1]))
    selected: list[tuple[int, int]] = []
    matched: list[dict] = []
    for start, end in ordered:
        if _overlaps(start, end, selected):
            continue
        selected.append((start, end))
        for code in sorted(candidates[(start, end)]):
            matched.append({"span": (start, end), "concept": concepts[code]})
    return matched, selected


def _remaining_text(text: str, consumed: list[tuple[int, int]]) -> str:
    chars = list(text)
    for start, end in consumed:
        chars[start:end] = " " * (end - start)
    # Preserve unknown Chinese verbatim. Stop phrases only help separate
    # recognized concepts in natural-language descriptions; without a
    # recognized anchor they can erase meaningful CJK substrings such as the
    # trailing “查询” in “中文查询”.
    if not consumed:
        return "".join(chars)
    _, _, stops = _compiled_aliases()
    stop_spans: list[tuple[int, int]] = []
    masked = "".join(chars)
    for pattern, _key in stops:
        for match in pattern.finditer(masked):
            start, end = match.span()
            if not _overlaps(start, end, stop_spans):
                stop_spans.append((start, end))
    for start, end in stop_spans:
        chars[start:end] = " " * (end - start)
    return "".join(chars)


def _render_group(group: list[str]) -> str:
    english = [value for value in group if not _CJK_RE.search(value)]
    if not english:
        return " OR ".join(group) if len(group) == 1 else "(" + " OR ".join(group) + ")"
    return " OR ".join(english) if len(english) == 1 else "(" + " OR ".join(english) + ")"


def resolve_research_query(q: str, mode: str = "auto") -> dict | None:
    """Resolve bilingual research terms to bounded alternative groups.

    Unknown CJK chunks remain literal groups and are also returned in
    ``unresolved`` so callers can explain that no curated concept matched them.
    Explicit modes retain the legacy keyword/exact/author/fuzzy contracts.
    """
    if (mode != "auto" or not isinstance(q, str) or not q or len(q) > 300 or not _CJK_RE.search(q)
            or query_key(q) in TOPIC_ALIASES.get("topics", {})):
        return None
    text = normalize_research_text(q)
    matched, consumed = _find_concepts(text)
    remaining = _remaining_text(text, consumed)

    concepts: list[dict] = []
    groups: list[list[str]] = []
    group_keys: set[tuple[str, ...]] = set()
    concept_codes: set[str] = set()
    max_groups = _contract()["max_groups"]
    max_alternatives = _contract()["max_alternatives"]
    alternatives_used = 0
    for match in matched:
        concept = match["concept"]
        if concept["id"] not in concept_codes:
            concepts.append({"id": concept["id"], "label": concept["label"]})
            concept_codes.add(concept["id"])
        for group in concept["groups"]:
            key = tuple(normalize_research_text(value) for value in group)
            if key in group_keys:
                continue
            if len(groups) >= max_groups or alternatives_used + len(group) > max_alternatives:
                raise ResearchQueryTooComplex(
                    f"研究方向过多，请缩短查询（最多 {max_groups} 个检索条件、{max_alternatives} 个同义词）"
                )
            groups.append(group)
            group_keys.add(key)
            alternatives_used += len(group)

    # English terms not covered by a curated concept stay literal AND terms.
    for token in _ASCII_TOKEN_RE.findall(remaining):
        groups.append([token])

    # Preserve unknown Chinese text as a literal FTS phrase and report it to
    # the caller; it is never silently dropped by stop-word cleanup.
    unresolved = _CJK_CHUNK_RE.findall(remaining)
    groups.extend([[chunk] for chunk in unresolved])
    if not groups:
        return None
    if len(groups) > max_groups:
        raise ResearchQueryTooComplex(
            f"研究方向过多，请缩短查询（最多 {max_groups} 个检索条件）"
        )
    if sum(map(len, groups)) > max_alternatives:
        raise ResearchQueryTooComplex(
            f"研究方向过多，请缩短查询（最多 {max_alternatives} 个检索词）"
        )
    rewrite = " AND ".join(_render_group(group) for group in groups)
    return {"groups": groups, "concepts": concepts, "rewrite": rewrite, "unresolved": unresolved}


def _compile_groups(groups: list[list[str]]) -> str | None:
    compiled = []
    for group in groups:
        alternatives = []
        for phrase in group:
            value = normalize_research_text(phrase).strip()
            if not value:
                continue
            # FTS5 double-quoted strings are phrases; doubling an embedded
            # quote is its documented escape. Resource entries are bounded,
            # but this also makes the helper safe for direct unit tests.
            quoted = '"' + value.replace('"', '""') + '"'
            alternatives.append(quoted)
        if not alternatives:
            raise ValueError("检索词组不能为空")
        compiled.append("(" + " OR ".join(alternatives) + ")")
    return " AND ".join(compiled) if compiled else None


def literal_research_groups(q: str) -> list[list[str]]:
    text = normalize_research_text(q)
    return [[word] for word in _ASCII_TOKEN_RE.findall(text) + _CJK_CHUNK_RE.findall(text)]


def compile_research_match(groups: list[list[str]]) -> dict:
    """Compile groups for cross-table English and localized FTS retrieval."""
    # SQLite Porter stems the English FTS query itself. Localized FTS uses
    # pre-stemmed terms, just like the static reader. Keep the raw form for
    # English so that e.g. generative does not get stemmed repeatedly.
    raw_groups = []
    for group in groups:
        if len(group) == 1 and _CJK_RE.search(group[0]):
            raw_groups.extend([[token] for token in localized_tokens(group[0])])
        else:
            raw_groups.append(group)
    compiled_groups, english_groups, token_groups = [], [], []
    seen = set()
    for group in raw_groups:
        english, localized = {}, []
        for value in group:
            if _CJK_RE.search(value):
                terms = localized_tokens(value)
                if len(terms) != 1:
                    raise ValueError("研究方向词典中的中文同义词必须是一个检索词")
                localized.extend(terms)
            else:
                token = stemmer(value.lower())
                english.setdefault(token, value)
                localized.append(token)
        key = frozenset(localized)
        if not key or key in seen:
            continue
        seen.add(key)
        localized = list(dict.fromkeys(localized))
        token_groups.append(localized)
        raw = list(english.values())
        compiled_groups.append({
            "english": _compile_groups([raw]) if raw else None,
            "localized": _compile_groups([localized]),
        })
        if raw:
            english_groups.append(raw)
    if len(token_groups) > _contract()["max_groups"] or sum(map(len, token_groups)) > _contract()["max_alternatives"]:
        raise ResearchQueryTooComplex(
            f"研究方向过多，请缩短查询（最多 {_contract()['max_groups']} 个检索条件、{_contract()['max_alternatives']} 个检索词）"
        )
    return {
        "groups": compiled_groups,
        "english": _compile_groups(english_groups),
        "localized": _compile_groups(token_groups),
    }


def research_token_groups(plan: dict) -> list[list[str]]:
    """Expand unresolved Chinese chunks with the reader's CJK bigram contract."""
    groups: list[list[str]] = []
    for group in plan["groups"]:
        if len(group) == 1 and _CJK_RE.search(group[0]):
            groups.extend([[token] for token in localized_tokens(group[0])])
        else:
            alternatives = []
            for value in group:
                if _CJK_RE.search(value):
                    alternatives.extend(localized_tokens(value))
                else:
                    alternatives.append(stemmer(value.lower()))
            alternatives = list(dict.fromkeys(alternatives))
            if alternatives:
                groups.append(alternatives)
    deduplicated, seen = [], set()
    for group in groups:
        key = tuple(sorted(group))
        if key not in seen:
            seen.add(key)
            deduplicated.append(group)
    return deduplicated

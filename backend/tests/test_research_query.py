import json
from pathlib import Path

from app.services.research_query import (
    compile_research_match,
    resolve_research_query,
    research_token_groups,
)
from app.services.search_tokens import localized_title_key, localized_tokens


def test_mixed_llm_kv_cache_memory_query_uses_longest_concepts_and_ignores_fillers():
    plan = resolve_research_query("LLM推理方向上的KV Cache的内存优化")

    assert {concept["id"] for concept in plan["concepts"]} >= {
        "large_language_models", "inference", "kv_cache", "memory_optimization",
    }
    assert plan["unresolved"] == []
    assert len(plan["groups"]) <= 12
    assert all(len(group) and all(" " not in term for term in group) for group in plan["groups"])
    assert "llm" in plan["rewrite"] and "cache" in plan["rewrite"] and "memory" in plan["rewrite"]


def test_kv_offload_and_edge_cooperation_queries_expand_to_english_groups():
    offload = resolve_research_query("KV卸载")
    for query in ("KV 卸载", "KV 缓存卸载", "KV Cache 卸载", "KV缓存 卸载"):
        assert resolve_research_query(query) == offload
    assert "kv_cache_offload" in {concept["id"] for concept in offload["concepts"]}
    assert {"kv", "cache", "offload"}.issubset(set(offload["rewrite"].lower().replace("(", "").replace(")", "").split()))

    edge = resolve_research_query("边缘设备分布式协同管理")
    assert {concept["id"] for concept in edge["concepts"]} >= {
        "edge_devices", "distributed_systems", "collaboration", "management_scheduling",
    }
    assert edge["unresolved"] == []
    assert len(research_token_groups(edge)) == 4
    assert 'inference' in {item['id'] for item in resolve_research_query('边缘设备协同推理')['concepts']}
    assert 'management_scheduling' in {item['id'] for item in resolve_research_query('协同调度')['concepts']}


def test_unknown_chinese_is_retained_and_expanded_with_reader_bigrams():
    plan = resolve_research_query("中文检索")
    assert plan["concepts"] == []
    assert plan["unresolved"] == ["中文检索"]
    assert research_token_groups(plan) == [["中文"], ["文检"], ["检索"]]
    assert compile_research_match(plan["groups"]) == {
        "groups": [
            {"english": None, "localized": '("中文")'},
            {"english": None, "localized": '("文检")'},
            {"english": None, "localized": '("检索")'},
        ],
        "english": None,
        "localized": '("中文") AND ("文检") AND ("检索")',
    }


def test_coarse_topics_and_english_legacy_queries_stay_on_their_existing_routes():
    assert resolve_research_query("投机解码") is None
    assert resolve_research_query("大模型") is None
    assert resolve_research_query("speculative decoding") is None
    assert resolve_research_query("KV卸载", "exact") is None
    assert resolve_research_query("KV卸载", "author") is None


def test_localized_titles_and_tokens_follow_the_static_reader_contract():
    assert localized_tokens("KV缓存") == ["kv", "缓存"]
    assert localized_tokens("检索增强") == ["检索", "索增", "增强"]
    assert localized_title_key("基于 KV-Cache 的优化！") == "zh 基于 kv cache 的优化"


def test_api_searches_three_curated_research_directions_and_returns_interpretation(
    client, db, sample_venue
):
    from app.models import Paper

    rows = [
        (
            "Efficient LLM Serving with KV Cache Compression",
            "Memory efficient inference reduces the memory footprint of key value cache.",
            "基于键值缓存压缩的大模型高效推理",
        ),
        (
            "KV Cache Offloading for Neural Inference",
            "We offload key value cache to CPU memory during inference.",
            "键值缓存动态卸载方法",
        ),
        (
            "Collaborative Edge Management for Distributed Device Scheduling",
            "A distributed cooperative edge system manages and schedules mobile devices.",
            "分布式边缘设备协同调度方案",
        ),
    ]
    papers = []
    for index, (title, abstract, title_zh) in enumerate(rows):
        paper = Paper(
            source="manual",
            doi=f"10.5555/research-query.{index}",
            title=title,
            title_zh=title_zh,
            title_norm=title.lower(),
            abstract=abstract,
            venue_id=sample_venue.id,
            year=2025,
            ccf_level="A",
            ccf_area="人工智能",
            official_url=f"https://doi.org/10.5555/research-query.{index}",
            venue_confirmed=1,
        )
        db.add(paper)
        papers.append(paper)
    db.commit()

    for query, expected_id in zip(
        ("LLM推理方向上的KV Cache的内存优化方向", "KV卸载技术", "边缘设备分布式协同管理方向"),
        [paper.id for paper in papers],
        strict=True,
    ):
        response = client.get("/api/search", params={"q": query})
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["match_mode"] == "research"
        assert result["total"] == 1
        assert result["items"][0]["id"] == expected_id
        assert result["query_concepts"]
        assert result["query_rewrite"]


def test_api_searches_and_normalizes_chinese_title_exact_and_partial(
    client, db, sample_venue
):
    from app.models import Paper

    paper = Paper(
        source="manual",
        doi="10.5555/chinese-title",
        title="Paged KV Cache Optimization",
        title_zh="KV Cache 缓存优化方法",
        title_norm="paged kv cache optimization",
        abstract="A method for reducing cache size.",
        venue_id=sample_venue.id,
        year=2025,
        ccf_level="A",
        ccf_area="人工智能",
        official_url="https://doi.org/10.5555/chinese-title",
        venue_confirmed=1,
    )
    db.add(paper)
    db.commit()

    exact = client.get("/api/search", params={"q": "KV Cache 缓存优化方法！"})
    assert exact.status_code == 200, exact.text
    assert exact.json()["total"] == 1
    assert exact.json()["items"][0]["id"] == paper.id
    assert exact.json()["items"][0]["title_zh"] == paper.title_zh

    partial = client.get("/api/search", params={"q": "缓存优化"})
    assert partial.status_code == 200, partial.text
    assert partial.json()["total"] == 1
    assert partial.json()["items"][0]["id"] == paper.id

    cross_index = client.get("/api/search", params={"q": "KV Cache缓存优化"})
    assert cross_index.status_code == 200, cross_index.text
    assert cross_index.json()["total"] == 1
    assert cross_index.json()["items"][0]["id"] == paper.id


def test_chinese_exact_bypasses_group_limit_and_literal_modes_match_fragments(client, db, sample_paper):
    title = '异构边缘设备分布式协同管理与大模型推理内存优化及缓存卸载技术'
    sample_paper.title_zh = title
    db.commit()
    for mode in ('exact', 'auto'):
        result = client.get('/api/search', params={'q': title, 'match': mode}).json()
        assert result['match_mode'] == 'exact'
        assert [row['id'] for row in result['items']] == [sample_paper.id]
    for mode in ('keywords', 'fuzzy'):
        result = client.get('/api/search', params={'q': '异构边缘', 'match': mode}).json()
        assert result['match_mode'] == mode
        assert [row['id'] for row in result['items']] == [sample_paper.id]


def test_full_chinese_title_shortcuts_only_auto_and_explicit_exact(client, db, sample_venue):
    from app.models import Paper

    query = '甲乙丙丁戊己庚辛'
    papers = [
        Paper(source='manual', doi=f'10.5555/chinese-modes.{index}',
              title=f'Localized title identity {index}', title_norm=f'localized title identity {index}',
              title_zh=query + suffix, venue_id=sample_venue.id, year=2025,
              ccf_level='A', ccf_area='人工智能', venue_confirmed=1,
              official_url=f'https://doi.org/10.5555/chinese-modes.{index}')
        for index, suffix in enumerate(('', '壬'), 1)
    ]
    db.add_all(papers)
    db.commit()

    for mode, expected_count in (('auto', 1), ('exact', 1), ('keywords', 2), ('fuzzy', 2)):
        response = client.get('/api/search', params={'q': query, 'match': mode})
        assert response.status_code == 200, response.text
        result = response.json()
        expected_mode = 'exact' if mode in ('auto', 'exact') else mode
        assert result['match_mode'] == expected_mode
        assert result['total'] == expected_count
        assert {item['id'] for item in result['items']} == {paper.id for paper in papers[:expected_count]}


def test_chinese_title_length_limit_applies_by_mode_and_identity(client, db, sample_venue):
    from app.models import Paper

    long_title = '甲乙' * 151
    paper = Paper(source='manual', doi='10.5555/known-long-chinese-title',
                  title='Known long Chinese title', title_norm='known long chinese title',
                  title_zh=long_title, venue_id=sample_venue.id, year=2025,
                  ccf_level='A', ccf_area='人工智能', venue_confirmed=1,
                  official_url='https://doi.org/10.5555/known-long-chinese-title')
    db.add(paper)
    db.commit()

    for mode in ('auto', 'exact'):
        response = client.get('/api/search', params={'q': long_title, 'match': mode})
        assert response.status_code == 200, response.text
        assert response.json()['match_mode'] == 'exact'
        assert response.json()['total'] == 1

    unknown_long = '丙丁' * 151
    for query, mode in ((long_title, 'keywords'), (long_title, 'fuzzy'),
                        (unknown_long, 'auto'), (unknown_long, 'keywords'), (unknown_long, 'fuzzy')):
        response = client.get('/api/search', params={'q': query, 'match': mode})
        assert response.status_code == 400
        assert '300' in response.json()['error']['message']


def test_research_ranks_direct_title_before_abstract_and_cross_language_hits(client, db, sample_venue):
    from app.models import Paper

    rows = [
        ('KV Cache Offloading', '', '键值缓存迁移'),
        ('Efficient decoding', 'Offloading the KV cache', '高效解码'),
        ('Optimizing KV Cache', '', '缓存卸载方案'),
    ]
    for i, (title, abstract, chinese) in enumerate(rows):
        db.add(Paper(source='manual', doi=f'10.5555/priority.{i}', title=title, abstract=abstract,
                     title_norm=title.lower(), title_zh=chinese, venue_confirmed=1,
                     year=2025, ccf_level='A', venue_id=sample_venue.id,
                     official_url=f'https://doi.org/10.5555/priority.{i}'))
    db.commit()
    result = client.get('/api/search', params={'q': 'KV 卸载'}).json()
    assert [row['title'] for row in result['items']] == [row[0] for row in rows]


def test_research_contract_matches_frontend_seed_copy():
    root = Path(__file__).resolve().parents[2]
    backend = json.loads((root / "seeds/research_concepts.json").read_text("utf8"))
    frontend = json.loads((root / "frontend/src/data/research_concepts.json").read_text("utf8"))
    assert backend == frontend

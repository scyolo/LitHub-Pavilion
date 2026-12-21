"""Exercise the production search verification script on the current format."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from app.models import PaperDirection
from app.services.snapshot import export_snapshot


def test_search_release_script_accepts_current_detached_direct_lookup(
    db, session_factory, sample_paper, sample_direction, tmp_path
):
    node=shutil.which('node')
    if node is None:
        pytest.skip('Node is required for the cross-language release script')
    db.add(PaperDirection(paper_id=sample_paper.id,direction_id=sample_direction.id))
    db.commit()
    manifest=export_snapshot(session_factory,tmp_path/'snapshot')
    root=Path(__file__).resolve().parents[2]
    env={**os.environ,'SNAPSHOT_DIR':str(tmp_path/'snapshot'),'SEARCH_SAMPLE_LIMIT':'1'}
    result=subprocess.run([node,str(root/'frontend/scripts/check-snapshot-search.js'),str(tmp_path/'report.json')],
                          cwd=root/'frontend',env=env,capture_output=True,text=True,encoding='utf-8',timeout=60)
    assert result.returncode==0,result.stdout+result.stderr
    report=json.loads((tmp_path/'report.json').read_text('utf-8'))
    assert report['revision']==manifest['revision']
    assert report['offline_title_identity_checks']==1


def test_search_release_script_checks_bilingual_research_and_translated_titles(
    db, session_factory, sample_venue, tmp_path
):
    node = shutil.which('node')
    if node is None:
        pytest.skip('Node is required for the cross-language release script')
    from app.models import Paper

    rows = [
        ("Efficient LLM Serving with KV Cache Compression", "Memory efficient inference improves the memory footprint of a key value cache.", "LLM 推理方向上的 KV Cache 内存优化"),
        ("KV Cache Offloading for Inference", "Offload key value cache to CPU memory during inference.", "KV Cache 动态卸载"),
        ("Collaborative Edge Management for Distributed Scheduling", "A distributed cooperative edge system manages and schedules mobile devices.", "边缘设备分布式协同管理"),
    ]
    for index, (title, abstract, title_zh) in enumerate(rows):
        db.add(Paper(source="manual", doi=f"10.5555/search-contract.{index}", title=title,
                     title_zh=title_zh, title_norm=title.lower(), abstract=abstract,
                     venue_id=sample_venue.id, year=2025, ccf_level="A", ccf_area="人工智能",
                     official_url=f"https://doi.org/10.5555/search-contract.{index}", venue_confirmed=1))
    db.commit()
    manifest = export_snapshot(session_factory, tmp_path / 'snapshot')
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, 'SNAPSHOT_DIR': str(tmp_path / 'snapshot'), 'SEARCH_SAMPLE_LIMIT': '1'}
    result = subprocess.run([node, str(root / 'frontend/scripts/check-snapshot-search.js')], cwd=root / 'frontend',
                            env=env, capture_output=True, text=True, encoding='utf-8', timeout=90)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report['revision'] == manifest['revision']
    assert report['bilingual_research_queries'] == 3
    assert report['translated_title_checks'] == 1
    assert report['offline_translated_title_identity_checks'] == len(rows)

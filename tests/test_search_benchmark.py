"""Small generated workloads only. CI never needs model weights or timing thresholds."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from bibdesk_rag.embeddings import ModelInfo
from tools import benchmark_search as bench


def test_latency_summary_uses_nearest_rank_p95():
    assert bench.summarize(list(range(20, 0, -1))) == {
        'calls': 20, 'median_ms': 10.5, 'p95_ms': 19,
    }


def test_scale_workload_keeps_real_search_paths_and_omits_relevance(tmp_path, monkeypatch):
    calls = []

    def encoder(options):
        def encode(texts):
            calls.extend(texts)
            return [[1.] + [0.] * 383 for _ in texts]

        info = ModelInfo(options.model, options.revision, 384, options.passage_prefix,
                         options.query_prefix, options.max_tokens, 'sentence-transformers/fixture')
        return SimpleNamespace(info=info, count_tokens=len, embed_documents=encode,
                               embed_query=lambda query: encode([query])[0])

    monkeypatch.setattr(bench, 'load_encoder', encoder)
    config, tasks, sha, counts = bench.prepare(tmp_path, 101, tmp_path / 'unused-cache')
    assert sha is None and counts == {'papers': 101, 'attachments': 101, 'chunks': 101, 'embeddings': 202}
    assert len(calls) == 200  # 100 unique title/abstract pairs, one repeat.
    before = {p: bench.digest(p) for p in tmp_path.rglob('*') if p.is_file()}
    for mode in bench.KEYWORD + bench.VECTOR:
        result = bench.measure(mode, config, tasks[:2])
        assert result['calls'] == 4 and 'quality' not in result
    assert before == {p: bench.digest(p) for p in tmp_path.rglob('*') if p.is_file()}


def test_fixed_benchmark_consistency():
    docs = Path(__file__).resolve().parents[1] / 'docs'
    datasets = json.loads((docs / 'search-benchmark-results.json').read_text())['datasets']
    search = json.loads((docs / 'search-evaluation-results.json').read_text())
    similar = json.loads((docs / 'similarity-improvement-results.json').read_text())
    assert datasets['search']['dataset_sha256'] == search['dataset_sha256']
    for name, key in [('context_all', 'current_default'), ('context_fulltext', 'current_fulltext')]:
        assert datasets['search']['modes'][name]['quality'] == search['modes'][key]['overall']
    for split in ('development', 'holdout'):
        ref = similar['reports'][split]
        assert datasets[split]['dataset_sha256'] == ref['dataset_sha256']
        expected = ref['methods']['title_anchor_hybrid']
        measured = datasets[split]['modes']['similar']
        assert measured['quality'] == pytest.approx(expected['overall'], rel=1e-12, abs=1e-12)
        rankings = [case['ranking'] for case in expected['cases']]
        assert measured['rankings_sha256'] == hashlib.sha256(json.dumps(rankings).encode()).hexdigest()
    for name, data in datasets.items():
        assert data['generated_files_unchanged']
        for result in data['modes'].values():
            assert result['calls'] == data['queries'] * (2 if name.isdigit() else 3)
            assert result['peak_rss_mib'] > 0 and 0 <= result['median_ms'] <= result['p95_ms']
            assert ('quality' in result) == (not name.isdigit())

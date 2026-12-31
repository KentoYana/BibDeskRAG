"""Offline search timings on fixed relevance sets and generated load-only libraries."""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import math
from multiprocessing import get_context
import os
from pathlib import Path
import platform
import resource
import sqlite3
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from bibdesk_rag.config import Config
from bibdesk_rag.context import build_context
from bibdesk_rag.database import connect
from bibdesk_rag.embeddings import SentenceTransformerBackend, model_is_cached
from bibdesk_rag.indexer import index_library
from bibdesk_rag.search import SQLiteSearch
from bibdesk_rag.semantic import semantic_search
from bibdesk_rag.semantic_config import SemanticOptions
from bibdesk_rag.similarity import similar_papers

if __package__:
    from . import evaluate_search as search, evaluate_similarity as similarity
else:
    import evaluate_search as search
    import evaluate_similarity as similarity

ROOT = Path(__file__).resolve().parents[1]
KEYWORD = ('metadata', 'all', 'fulltext', 'context_all', 'context_fulltext')
VECTOR = ('semantic', 'similar')
SIZES = (1000, 10000)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def load_encoder(options):
    if not model_is_cached(options):
        raise ValueError('The pinned model is not cached. No downloads are allowed.')
    import torch
    torch.set_num_threads(1)
    return SentenceTransformerBackend(options)


def topic(i):
    return f'topic{i % 100:03d}'


def scale_library(root, size, options, backend):
    """Repeat 100 templates with unique keys and CSVs. No relevance labels."""
    bib = root / 'refs.bib'
    with bib.open('x', encoding='utf-8') as stream:
        for i in range(size):
            name = f'item{i}.csv'
            (root / name).write_text(f'topic,item\n{topic(i)},{i}\n', encoding='utf-8')
            stream.write(f'@article{{Item{i},title={{Study of {topic(i)}}},'
                         f'abstract={{Synthetic measurements for {topic(i)}.}},'
                         f'Bdsk-File-1={{{name}}}}}\n')
    config = Config(bib, root / 'derived/index.sqlite3', semantic=options)
    # Only construction is accelerated. Each distinct input still uses the real model.
    class Templates:
        info = backend.info
        count_tokens = backend.count_tokens
        vectors = {}

        def embed_documents(self, texts):
            if texts[0] not in self.vectors:
                self.vectors.update(zip(texts, backend.embed_documents(texts), strict=True))
            return [self.vectors[t] for t in texts]

    index_library(config, backend=Templates())
    return config


def prepare(root, name, cache):
    with similarity.offline_network_guard():
        if name == 'search':
            data, sha = search.load_dataset(search.DATASET)
            _, config, _ = search.materialize(data, root)
            tasks = [(q['query'], None, q['relevance']) for q in data['queries']]
        else:
            options = SemanticOptions(enabled=True, cache_dir=cache, batch_size=8)
            backend = load_encoder(options)
            if isinstance(name, int):
                config = scale_library(root, name, options, backend)
                tasks = [(topic(i), f'Item{i}', None) for i in range(20)]
                sha = None
            else:
                fixture = 'similarity_holdout.json' if name == 'holdout' else 'similarity_evaluation.json'
                data, sha = similarity.load_dataset(ROOT / 'tests/fixtures' / fixture)
                config, _ = similarity.materialize(data, root, options, backend)
                titles = {p['citekey']: p['title'] for p in data['papers']}
                tasks = [(titles[s['citekey']], s['citekey'], s['relevance']) for s in data['seeds']]
        with closing(connect(config.database, readonly=True, bib=config.bib)) as db:
            counts = {k: db.execute(f'SELECT count(*) FROM {k}').fetchone()[0]
                      for k in ('papers', 'attachments', 'chunks', 'embeddings')}
        if isinstance(name, int) and list(counts.values()) != [name, name, name, name * 2]:
            raise ValueError(f'Incomplete scale fixture: {counts}')
        return config, tasks, sha, counts


def run_query(mode, config, engine, backend, query, seed):
    if mode == 'similar':
        return similar_papers(config, seed, top=10)['results']
    if mode == 'semantic':
        # In the title-to-paper experiment the seed is not an eligible result.
        return semantic_search(config, query, 11 if seed else 10, backend=backend)
    if mode.startswith('context_'):
        return build_context(engine, query, scope=mode.removeprefix('context_'),
                             top=10, per_paper=2, max_chars=100000)['results']
    return engine.search(query, scope=mode, top=10, per_paper=2)


def summarize(samples):
    return {'calls': len(samples), 'median_ms': round(median(samples), 4),
            'p95_ms': round(sorted(samples)[math.ceil(.95 * len(samples)) - 1], 4)}


def measure(mode, config, tasks):
    scale = tasks[0][2] is None
    times, cases = [], []
    with similarity.offline_network_guard(), closing(
        connect(config.database, readonly=True, bib=config.bib)
    ) as db:
        engine = SQLiteSearch(db)
        backend = load_encoder(config.semantic) if mode == 'semantic' else None
        if scale and mode == 'semantic':
            tasks = [(q, None, None) for q, _, _ in tasks]
        run_query(mode, config, engine, backend, *tasks[0][:2])
        for iteration in range(2 if scale else 3):
            for i, (query, seed, relevance) in enumerate(tasks):
                start = perf_counter_ns()
                rows = run_query(mode, config, engine, backend, query, seed)
                times.append((perf_counter_ns() - start) / 1e6)
                rank = list(dict.fromkeys(r['citekey'] for r in rows if r['citekey'] != seed))[:10]
                if iteration:
                    if rank != cases[i]['ranking']:
                        raise ValueError('Ranking changed between repetitions')
                else:
                    cases.append({'ranking': rank, 'relevance': relevance})
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result = {**summarize(times), 'peak_rss_mib': round(rss / (2**20 if sys.platform == 'darwin' else 1024), 2),
              'rankings_sha256': hashlib.sha256(json.dumps([c['ranking'] for c in cases]).encode()).hexdigest()}
    if not scale:
        if mode in VECTOR:
            for c in cases:
                c['metrics'] = similarity.per_query_metrics(c['ranking'], c['relevance'])
            result['quality'] = similarity.aggregate(cases)
        else:
            result['quality'] = search.metrics([
                {'ranking': c['ranking'], 'relevant': [k for k, v in c['relevance'].items() if v > 0]}
                for c in cases])
    return result


def isolated(function, *args):
    # A fresh interpreter per cell isolates peak RSS from index construction and other modes.
    with ProcessPoolExecutor(max_workers=1, mp_context=get_context('spawn')) as pool:
        return pool.submit(function, *args).result()


def benchmark(name, cache):
    with TemporaryDirectory(prefix='bibdesk-search-benchmark-') as directory:
        root = Path(directory).resolve()
        config, tasks, sha, counts = isolated(prepare, root, name, cache)
        before = {p: digest(p) for p in root.rglob('*') if p.is_file()}
        modes = KEYWORD if name == 'search' else VECTOR if isinstance(name, str) else KEYWORD + VECTOR
        results = {}
        for mode in modes:
            results[mode] = isolated(measure, mode, config, tasks)
            print(name, mode, results[mode]['median_ms'], 'ms', flush=True)
        if before != {p: digest(p) for p in root.rglob('*') if p.is_file()}:
            raise ValueError('Generated files changed during retrieval')
        return {'dataset_sha256': sha, 'counts': counts, 'queries': len(tasks),
                'generated_files_unchanged': True, 'modes': results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-cache', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error('Choose a new output file')
    for key in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'HF_HUB_OFFLINE',
                'HF_HUB_DISABLE_TELEMETRY'):
        os.environ[key] = '1'
    os.environ['TOKENIZERS_PARALLELISM'] = 'false'
    cache = args.model_cache.resolve()
    report = {
        'started_utc': datetime.now(timezone.utc).isoformat(),
        'platform': platform.platform(), 'python': platform.python_version(),
        'sqlite': sqlite3.sqlite_version, 'packages': {p: version(p) for p in
            ('sentence-transformers', 'transformers', 'torch', 'numpy', 'bibdeskparser')},
        'model': SemanticOptions().model, 'revision': SemanticOptions().revision,
        'script_sha256': digest(Path(__file__)), 'torch_threads': 1,
        'scope': 'Offline synthetic data, warm API calls, one warm-up per cell, fresh process peak RSS including imports and any query model.',
        'datasets': {},
    }
    for name in ('search', 'development', 'holdout', *SIZES):
        report['datasets'][str(name)] = benchmark(name, cache)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2)
        stream.write('\n')


if __name__ == '__main__':
    main()

# 検索性能の基準測定 / Search performance baseline

2027-01-01 JST · [bacae3d](https://github.com/KentoYana/BibDeskRAG/commit/bacae3d295d81382902b90c7985b2df8d754cdd5) · Apple M1 (8 cores), 16 GiB · macOS 26.7.4 arm64 · Python 3.14.10

[測定値 / Measurements](search-benchmark-results.json) · [順位照合 / Ranking checks](search-benchmark-comparison.json) · [測定コード / Runner](../tools/benchmark_search.py)

## 判定

- [#9](search-evaluation.md) の生成175文献・40問で、既定と広域のContext各40問の上位文献の順序が、公開版 `c387a61` を同じ環境で再実行した結果と一致しました。保存済みの分類別指標と出典集計も一致しました。本文だけに手掛かりがある場合は広域検索が有効ですが、添付のない識別子4問は拾えません。
- [#20](similarity-improvements.md) の開発・ホールドアウト各52文献で、旧最大cosine、語彙TF-IDF、現行の類似論文検索の3方式×76起点、全228件の順位が保存値と一致しました。ホールドアウトの事前条件7件もすべて合格しました。固定集合の回帰確認であり、実ライブラリでの品質や速度の変化は評価していません。

## 固定集合 / Fixed datasets

| Set | Method | Recall@10 | MRR@10 | nDCG@10 | Empty controls | Median ms | p95 ms | Peak MiB |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| search | Keyword · metadata | 0.4571 | 0.4571 | — | 5/5 | 0.073 | 0.183 | 40.0 |
| search | Keyword · all | 0.5429 | 0.5429 | — | 5/5 | 0.141 | 0.347 | 40.5 |
| search | Keyword · fulltext | 0.8857 | 0.8857 | — | 5/5 | 0.061 | 0.116 | 40.0 |
| search | Context · all | 0.5429 | 0.5429 | — | 5/5 | 0.259 | 0.478 | 40.7 |
| search | Context · fulltext | 0.8857 | 0.8857 | — | 5/5 | 0.269 | 0.458 | 40.6 |
| development | Semantic | 0.7389 | 1.0000 | 0.8295 | 0/4 | 17.949 | 21.082 | 980.5 |
| development | Similar Papers | 0.6278 | 0.9639 | 0.6652 | 4/4 | 14.999 | 17.144 | 43.3 |
| holdout | Semantic | 0.6937 | 0.9531 | 0.8114 | 0/4 | 16.541 | 18.504 | 978.2 |
| holdout | Similar Papers | 0.4750 | 0.9594 | 0.6093 | 4/4 | 14.322 | 15.801 | 43.3 |

## 規模別の負荷試験 / Scale tests

| Method | 1k median ms | 1k p95 ms | 1k peak MiB | 10k median ms | 10k p95 ms | 10k peak MiB |
|---|---:|---:|---:|---:|---:|---:|
| Keyword · metadata | 0.193 | 0.217 | 40.1 | 0.331 | 0.378 | 41.6 |
| Keyword · all | 0.550 | 0.673 | 40.6 | 1.539 | 1.712 | 44.3 |
| Keyword · fulltext | 1.677 | 1.790 | 40.4 | 141.406 | 163.121 | 44.2 |
| Context · all | 1.435 | 1.704 | 41.3 | 6.405 | 7.053 | 47.9 |
| Context · fulltext | 2.647 | 2.887 | 41.1 | 142.858 | 150.648 | 48.4 |
| Similar Papers | 158.418 | 179.426 | 81.1 | 1594.808 | 1663.710 | 395.7 |
| Semantic | 26.488 | 27.056 | 980.6 | 175.568 | 197.797 | 945.9 |

### 読み方と制約

- **分母**　search は正例35問と該当なし5問。development は正例36起点と対照4起点、holdout は正例32起点と対照4起点です。Recall・MRR・nDCG は重複を除いた上位10文献について正例のみを平均しました。Empty controls は対照のうち空結果だった件数です。集合間で入力と正解が異なります。
- **意味検索の補足実験**　Semantic は #20 の起点タイトルを自由文として入力し、11件取得後に起点自身を除外して上位10件を評価しました。Similar Papers は起点のcitekeyを使い、保存済みベクトルと候補棄却を利用します。Semantic は対照でも常に候補を返しました。タイトル入力の実験は #20 の事前条件には含めていません。
- **負荷試験**　100種類の短いタイトル・要旨を均等に反復し、各文献に固有のcitekeyと1チャンクのCSVを付けました。文献ごとに2本の384次元E5ベクトルを保存し、索引作成時だけ同じ入力の計算を再利用しました。最初の20トピックを検索し、Similar Papers は対応する20件を起点にしました。1トピックに10件または100件が該当します。反復による同点が多いため、負荷試験には関連度を付けていません。
- **時間とメモリ**　1方式・1集合ごとに新しいプロセスを起動し、最初の1問を1回実行後、固定集合は全問3周、負荷試験は20問2周を直列実行しました。表は全呼び出しの中央値と小さい順の第 `ceil(0.95 × n)` 番目です。上位10件、本文は文献あたり2件まで、Contextは最大100,000文字。Python API呼び出しを計測し、CLI・通信・索引構築・モデル初期化・評価集計は時間に含めません。Keyword・Contextは接続を再利用し、Semantic・Similar PapersはAPI内で毎回接続します。Semanticは毎回クエリをCPUで埋め込みます。
- **ピークRSS**　各検索プロセスの `ru_maxrss` をMiB換算しました。Python・依存ライブラリ・ウォームアップ・Semanticのモデル読み込みを含み、索引作成は別プロセスです。検索1回の追加メモリやシステム全体の使用量ではありません。各条件の実行は1回で、OSのキャッシュや他の負荷は統制していません。

### 次の調査候補

1. **類似論文検索**は1万件で中央値1.59秒、ピーク396 MiBでした。保存済みベクトルの読み出し・検証と全候補の語彙計算を分けて測る価値があります。
2. **全添付の本文検索**は千件から1万件で中央値が約84倍になりました。別途同じ規模の生成書誌・CSVで `topic000` のSQLを確認すると、SQLite 3.51.0 の `EXPLAIN QUERY PLAN` は両規模とも `fulltext` で `SCAN p USING INDEX papers_doi`、`all` で `SEARCH p USING INDEX sqlite_autoindex_papers_1 (citekey=?)` を示しました。文献と添付の結合が調査候補です。実行計画だけでは時間差の原因を確定できません。速度を優先して既定方式に限定すると、書誌候補外の正解を取りこぼす場合があります。

## Reproduction / 再現手順

既存のsemantic依存と固定版のモデルキャッシュを使います。出力先は新規の一時領域です。モデルの取得、利用者設定の選択、実索引の更新は行いません。

```sh
cache="$PWD/.local/semantic-validation/data/models"  # existing pinned cache
out=$(mktemp -d)
.venv/bin/python tools/evaluate_search.py --output "$out/search.json"
.venv/bin/python tools/evaluate_similarity_improvements.py --model-cache "$cache" --output "$out/similar"
.venv/bin/python tools/benchmark_search.py --model-cache "$cache" --output "$out/timings.json"
```

The runner writes the timings and fixed-set scores. The separate comparison file
records this run's checks against earlier results. For #9, run the archived
`c387a61` evaluator with its own `src` on `PYTHONPATH` in the same environment.
Compare `current_default` and `current_fulltext` by query ID. Omitting
`--baseline-python` reuses current code for the evaluator's `baseline` field.
That field was excluded from the release comparison. All 80 rankings matched.
The saved [search report](search-evaluation-results.json) also matched on overall
and per-category scores and citation counts. For #20, compare the three methods
by split and seed with [the frozen results](similarity-improvement-results.json).
All 228 rankings matched and all seven holdout gates passed. The comparison uses
SHA-256 of the ID-to-ranking map serialized with sorted keys and compact JSON.
The timings file hashes the ordered list of rankings with Python's default JSON
format. Relevance metrics were independently checked to 1e-12 tolerance.

### Interpretation

The fixed lexical task has 35 positive queries and five negative controls.
The two 52-paper similarity sets have 36 and 32 positive seeds respectively,
plus four controls each. Quality metrics average over positive cases only.
Empty controls count abstentions. The additional Semantic experiment uses
each seed title as a query, takes 11 hits and removes the seed before scoring
the top ten. It returned candidates for every negative control. Similar Papers
uses the seed key and can abstain. Only the latter is the production policy
under the preregistered #20 gates.

The load test repeats 100 distinct title/abstract pairs evenly with unique keys,
one CSV chunk and two real 384-dimensional E5 vectors per paper. Identical inputs
reuse embeddings during setup. Twenty topics or corresponding seeds are queried
twice. Duplicate templates create ties, so these sets measure load only.
The fixed sets run three passes. Each cell uses a fresh process and one untimed
warm-up call. Timings cover sequential Python API calls, including query
embedding for Semantic and per-call database opening for both vector modes.
Keyword and Context reuse a connection. Context uses 100,000 characters and
up to two excerpts per paper. The p95 uses nearest rank. Peak RSS includes
interpreter, imports, warm-up and any model loading. Index construction runs
separately. This is a single-machine run with uncontrolled OS caches and load.

At 10,000 papers, Similar Papers reached a median of 1.59 s and a process peak
of 396 MiB. Profile vector validation and lexical scoring separately. Broad
keyword search grew about 84-fold. On both generated scales, SQLite 3.51.0
scanned papers via `papers_doi` for `fulltext` and used citekey lookups for
`all` on `topic000`. Investigate the attachment join before attributing the
slowdown to any single cause. The default scope can miss relevant text outside
its metadata candidates. These results do not establish real-library relevance,
end-to-end client latency or a speed change since release.

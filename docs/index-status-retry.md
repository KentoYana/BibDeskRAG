# 索引状態と選択的な再抽出 / Index status and selective retry

## 日本語

`bibdesk-rag --index status --format json` と読み取り専用MCPの
`get_index_status()` で、ライブラリの識別情報、保存済みBibTeX SHA-256、
最終成功日時、索引世代、文献・添付・チャンク数、抽出状態別件数を確認できます。
MCPは現在の原本を読まず、`freshness: "unverified"`（鮮度未確認）を返します。
日時が新しくても、現在の原本との一致は保証しません。`excluded` は画像・動画の
意図的な対象外で、抽出失敗とは区別します。

`index_generation` は成功した更新ごとに変わる識別子です。原本に変更のない更新でも
変わります。処理がロールバックされた場合は以前の世代が保持されます。古い索引に
保存値がなければ `null` とし、次に明示的な更新が成功すると保存します。
`last_successful_update` は保存済みのUnix時刻（秒の文字列）です。成功した更新は
全添付の抽出成功を意味せず、残存する問題は状態別件数で確認します。

### 抽出エラーの切り分け

同じ設定で次の順に確認します。いずれも索引を更新しません。個人の索引を
代理で診断する場合は、事前に利用者の明示的な許可を得てください。

1. `bibdesk-rag --index status --format json` の `extraction_status` で、保存済みの
   添付件数を状態別に確認します。複数文献からの同一パスの参照は1件です。
2. `bibdesk-rag --paper attachments Example2025 --format json` で対象文献の
   `attachment_id`、`extraction_status`、`error_message`、ZIPなら `members` を確認します。
   リンク解決や読み取り前に失敗した場合、以前のメンバー情報が残ることがあります。
3. 整合性を疑う場合は `bibdesk-rag --index check --format json` を使います。
   FTS検査はDBをメモリに複製します。`ok` と `issues` はDB・FTS・意味索引の検査結果です。
   `ok: true` でも `extraction_failures` に添付が残ることがあります。この一覧は
   `ok`、`excluded`、`unsupported` を除き、更新結果の `remaining_issues` は
   `unsupported` を含みます。

| 状態・診断の例 | 判断と対処 |
|---|---|
| `ok` / `excluded` | 対応範囲の抽出成功 / 画像・動画の意図的な除外。通常は再試行不要です。 |
| `unsupported` | 未対応の拡張子や入れ子ZIPです。[対応形式](file-formats.md)を確認し、対応追加まで同じ条件での再試行を避けます。 |
| `encrypted` | 空パスワードで開けないPDFです。書誌情報を使い、閲覧権限のある原本で確認します。暗号化されたZIPメンバーは外側の `error` になり得ます。 |
| `no_text` | 空表・空白ページ・画像主体のPDF・全ページの抽出例外など。ページ別診断を確認し、スキャン画像と断定しません。OCRは自動実行しません。 |
| `partial` | 抽出できた範囲だけが検索対象です。PDFのページ、ZIP内の失敗箇所を確認します。DOC・XLS・iWorkは仕様上、正常に読めても部分抽出です。 |
| `error` と欠損・参照解決・アクセス失敗 | BibDeskでリンク先とアクセス可否を確認します。`.unresolved-*` は診断用の仮パスです。参照を自動修正せず、利用可能になってから差分更新します。 |
| `error` / `partial` と容量・チャンク数・展開量・圧縮率の上限 | 診断と設定値を照合します。危険なパス、重複名、シンボリックリンクの拒否も保護動作です。強制展開や一律の上限緩和は避けます。 |
| 読み取り可能な対応形式で解析例外 | ファイルの構造・文字コード、対応範囲、解析ライブラリの版を確認します。正常な生成データで再現する失敗や版間の退行は不具合候補です。 |

PDFのフォント定義の競合やストリーム処理上限はページ別の診断にも現れます。
端末の `Parser diagnostics` はログ件数です。添付件数には加算しません。
索引更新自体が中断した場合は、先に設定・整合性・処理中の原本変更を確認します。
ロールバック後の保存状態は前回成功時のものです。報告にはバージョン、形式、
匿名化した診断と最小の生成例を使い、パスや本文を含むJSONをそのまま共有しません。

### 一次抽出の制限と中断時の復旧

索引更新では、抽出対象の添付ごとに別のプロセスで一次抽出を行います。
ZIP内の全メンバーで1回分の制限を共有します。設定ファイルの `[extraction]` で
`worker_timeout_seconds`（既定120秒、整数1〜86400）と `worker_memory_mb`
（既定1024 MiB、整数1〜65536）を指定できます。起動と出力の読み取りも時間に含みます。
標準出力と標準エラーの合計上限は128 MiBです。強制停止後の終了待ちは最長1秒です。

- macOSでは常駐メモリ（RSS）を約25ミリ秒間隔で監視します。測定の合間の瞬間的な
  超過を防ぐ保証はありません。LinuxではRSS監視に加え、解析前に仮想アドレス空間を
  `RLIMIT_AS` で制限します。既存の厳しい制限は維持します。
- 時間超過は `timeout`、検出したメモリ超過・メモリ確保失敗・出力超過は
  `resource-limit`、原因を特定できない異常終了は `error` です。その添付の古い
  チャンクを消去し、次の添付へ進みます。保存後も問題が残れば、進捗には100%の
  代わりに再利用分を含む該当件数を表示します。
- 抽出中のCtrl+C（終了コード130）、ワーカーの起動失敗、監視不能では未確定の
  更新をロールバックします。原因を確認して同じ設定で `--index update` を再実行します。
  中断した処理で指定した再試行条件が必要なら、同じ指定を付け直します。

ワーカーの時間・メモリ設定だけを変えても保存済みの失敗は再試行されません。
原因を確認後、添付IDと状態を組み合わせれば対象を1件に絞れます。
本文パーサーの診断は `--verbose` でも結果を返したワーカーごとに総件数と最大3例に
制限されます。親プロセスの書誌解析では従来どおり詳細な警告を表示します。

### 再試行の判断

原因の解消や抽出処理の修正後に、同じ内容でも再抽出したい添付を選びます。
以下の `update` は派生索引に書き込む明示操作です。リンク切れは通常 `error` で、
`--retry-status missing` は指定できません。

```sh
bibdesk-rag --paper attachments Example2025 --format json
bibdesk-rag --index update --retry-citekey Example2025 --retry-status error
bibdesk-rag --index update --retry-attachment 12
bibdesk-rag --index update --retry-attachment 12 --retry-status timeout
bibdesk-rag --index update --retry-status timeout --retry-status resource-limit
bibdesk-rag --index update --retry-path "/absolute/path/to/supplement.csv"
bibdesk-rag --index update --retry-status error --retry-status partial --format json
```

- `--retry-citekey`、`--retry-attachment`、`--retry-path` は繰り返し指定でき、
  いずれかで選ばれた添付を対象にします。同じ添付を複数文献が共有していても処理は1回です。
- `--retry-status` は更新前の索引に保存された状態で対象を絞ります。複数の状態はORです。
  識別子を指定せず状態だけを指定すると、その状態の全リンク済み添付が対象です。
- 状態は `ok`、`partial`、`unsupported`、`empty`、`encrypted`、`error`、
  `image_only`、`no_text`、`timeout`、`resource-limit` を指定できます。
- 画像・動画の `excluded` は再抽出しません。未登録citekey・不明ID・現在のライブラリに
  リンクのないパスはエラーにし、更新をロールバックします。相対パスは実行ディレクトリ基準です。
- 再試行指定は `--index update` 専用です。通常の差分更新も行うため、原本・抽出方式・
  オプションが変わった別の添付は通常どおり更新します。正常な未変更添付は再利用します。
- `--verify-hashes` は内容を確認する指定で、内容が同じ添付の強制再抽出ではありません。
  選択的再試行はstat/hashが同じでも対象を再抽出します。

JSONの `errors` は今回記録した抽出診断、`new_issues` は以前に問題として記録されて
いなかった添付の問題数、`resolved_issues` は以前の問題から `ok` に変わった件数、
`remaining_issues` は更新後に索引に残る問題の状態別件数です。後者は再利用した添付も
含み、`ok` と `excluded` を含みません。`retry.selected/attempted` は選択した対象と
その処理試行数で、抽出成功数ではありません。本文が取れない場合は添付情報の状態・
診断を併せて確認してください。

#### 生成した11件の添付での検証例

[回帰テスト](../tests/test_index_status_retry.py)では `ok` と `excluded` が各1件、
`error` 4件、`no_text` 2件、`encrypted`・`partial`・`unsupported` が各1件です。
残件は9件、`check` の添付一覧は8件です。無変更で再更新すると、再利用により
`errors` には欠損とサイズ超過の2件だけが残ります。`error` と `partial` をまとめて
再試行すると5件を処理しますが、2件は抽出前に止まり、抽出器を呼ぶのは3件、
解消は0件です。件数の減少だけで復旧を判断せず、対象の状態と必要な本文を確認します。

### 検索時の出典

`build_context` のJSONは、`index` に同じ索引情報、`search_scope` に実際の書誌候補と
本文検索対象を返します。`fulltext_citekeys: null` は索引全体、配列は選択文献、空配列は
対象なしです。`fulltext_scope: "not_searched"` は明示した書誌条件に候補がなかった
場合です。書誌候補には従来の件数上限があり、対象の一覧は全関連文献の網羅を意味しません。
各出典には保存済みの `content_hash`（添付SHA-256）、`indexed_bib_hash`、
`index_generation` が付きます。書誌情報だけの候補では `content_hash` は `null` です。
ZIP内のチャンクは外側の添付のハッシュを使い、メンバーの位置も保持します。
検索・原文・世代は1つのSQLiteスナップショットで取得します。
これらは現在のファイルを再検証した証拠や、科学的主張の検証結果ではありません。

## English

Use `bibdesk-rag --index status --format json` or the read-only MCP tool
`get_index_status()` to inspect library identity, saved BibTeX SHA-256, the last
successful update, index generation, paper/attachment/chunk counts, and counts by
extraction state. MCP never reads current source files. It returns
`freshness: "unverified"`; a recent timestamp does not establish agreement with
current sources. `excluded` identifies intentionally excluded images/videos,
separately from extraction failures.

`index_generation` changes after every successful update, including updates with
unchanged sources. Rollback retains the previous generation. Older indexes with
no saved generation return `null` until the next explicit successful update.
`last_successful_update` is the saved Unix timestamp in seconds, represented as a
string. A successful update can still contain extraction failures; inspect the
state counts for remaining problems.

### Diagnosing extraction problems

Use the same configuration for these read-only checks. Obtain explicit permission
before diagnosing another person's local index.

1. Run `bibdesk-rag --index status --format json`. The saved `extraction_status`
   counts each attachment path once, even when several papers share it.
2. Run `bibdesk-rag --paper attachments Example2025 --format json`. Inspect
   `attachment_id`, `extraction_status`, `error_message` and ZIP `members`.
   After a link or pre-read failure, the member list may describe an earlier version.
3. If integrity is in doubt, run `bibdesk-rag --index check --format json`.
   The FTS check copies the database into memory. The `ok` and `issues` fields
   describe database, FTS and semantic index checks. Even with `ok: true`,
   `extraction_failures` can list attachments. It omits `ok`, `excluded` and
   `unsupported`. The update report's `remaining_issues` includes `unsupported`.

| State or diagnostic | Interpretation and action |
|---|---|
| `ok` / `excluded` | Extraction succeeded within the supported scope, or an image/video was intentionally excluded. Usually no retry is needed. |
| `unsupported` | Check [format support](file-formats.md). Retrying the same unsupported extension or nested ZIP will not add support. |
| `encrypted` | A PDF requires a password. Use metadata and consult an authorized original. An encrypted ZIP entry can instead cause an outer `error`. |
| `no_text` | Check for empty tables, blank pages, scans or page extraction exceptions. Read page diagnostics before assuming an image-only PDF. No OCR runs automatically. |
| `partial` | Only extracted portions are searchable. Check individual pages and ZIP members. DOC, XLS and iWork extraction is partial by design. |
| `error` with missing files, unresolved references or access failures | Check the link in BibDesk and verify availability and permissions. Treat `.unresolved-*` as a diagnostic placeholder. Leave links untouched and update once access is restored. |
| `error` / `partial` with size, chunk, expansion or compression limits | Compare diagnostics with configured limits. Unsafe paths, duplicate names and symlinks also trigger protective refusals. Avoid forced unpacking or blanket limit increases. |
| Parser exception on a readable supported file | Check structure, encoding, format limitations and parser versions. Investigate failures on valid generated fixtures and regressions between versions as potential defects. |

PDF font conflicts and stream processing limits can appear in page diagnostics.
The terminal's `Parser diagnostics` counts log messages. Keep that count separate
from attachment totals. If the update itself aborts, check configuration, integrity
and concurrent source changes first. Rollback preserves the last successful state.
Report versions, format, sanitized diagnostics and a minimal generated example.
Keep raw JSON containing paths or excerpts private.

### Primary extraction limits and recovery

Index updates run primary extraction in a fresh process for each attachment being
parsed. All members of a ZIP share one budget. Under `[extraction]`, set
`worker_timeout_seconds` (default 120 seconds, integer 1–86400) and
`worker_memory_mb` (default 1024 MiB, integer 1–65536). The deadline includes
startup and reading output. Standard output and error together are capped at
128 MiB. The parent waits up to one second to reap a worker after forced termination.

- On macOS, the parent samples resident memory (RSS) about every 25 ms. Short
  spikes can escape detection. Linux also applies `RLIMIT_AS` to virtual address
  space before parsing and preserves any stricter inherited limit.
- A missed deadline records `timeout`. Detected memory excess, allocation failure
  and excessive output record `resource-limit`. An unexplained abnormal exit
  records `error`. The indexer removes stale chunks for that attachment and
  continues. If issues remain after commit, the progress line shows the affected
  file count, including reused results, in place of 100%.
- Ctrl+C during extraction (exit 130), worker startup failure or unavailable
  monitoring rolls back the pending update. Check the cause, then rerun
  `--index update` with the same configuration and any needed retry selectors.

Changing just the time or memory budget leaves saved failures in place. After
reviewing the cause, combine an attachment ID and a status to retry one file.
Even with `--verbose`, each worker returning results reports a total diagnostic
count and up to three samples. Verbose bibliography warnings in the parent
remain unchanged.

### When to retry

After correcting a cause or fixing a parser, select unchanged attachments that
need re-extraction. The following `update` commands write to the derived index.
Broken links normally appear as `error`. The CLI does not accept `--retry-status missing`.

```sh
bibdesk-rag --paper attachments Example2025 --format json
bibdesk-rag --index update --retry-citekey Example2025 --retry-status error
bibdesk-rag --index update --retry-attachment 12
bibdesk-rag --index update --retry-attachment 12 --retry-status timeout
bibdesk-rag --index update --retry-status timeout --retry-status resource-limit
bibdesk-rag --index update --retry-path "/absolute/path/to/supplement.csv"
bibdesk-rag --index update --retry-status error --retry-status partial --format json
```

- Repeatable `--retry-citekey`, `--retry-attachment` and `--retry-path` select the
  union of their attachments. Shared attachments are processed once.
- `--retry-status` filters those targets using their saved pre-update states.
  Multiple statuses are alternatives. With no identity selectors, statuses alone
  select all currently linked attachments in those states.
- Accepted states are `ok`, `partial`, `unsupported`, `empty`, `encrypted`,
  `error`, `image_only`, `no_text`, `timeout` and `resource-limit`.
- Excluded images/videos are never force-extracted. Unknown citekeys/IDs and paths
  not linked to the current library fail and roll back the update. Relative paths
  are resolved from the current working directory.
- Retry selectors require `--index update`. Normal incremental maintenance still
  occurs, so other attachments with changed sources, extraction policy or options
  are updated normally. Unchanged healthy attachments are reused.
- `--verify-hashes` checks content; it does not force extraction when content is
  identical. Retry forces selected attachments even when stat/hash is unchanged.

In JSON, `errors` contains extraction diagnostics recorded in this run;
`new_issues` counts attachments not previously recorded as problematic;
`resolved_issues` counts previously problematic attachments now `ok`;
`remaining_issues` counts post-update problems by state, including reused
attachments but excluding `ok` and `excluded`. `retry.selected/attempted` counts
targets and processing attempts, not successful extractions. Inspect attachment
states and diagnostics when text is unavailable.

**Generated example.** The [regression test](../tests/test_index_status_retry.py)
uses 11 synthetic attachments. It records one each of `ok` and `excluded`, four
`error`, two `no_text`, and one each of `encrypted`, `partial` and `unsupported`.
Nine issues remain and `check` lists eight attachments. On an unchanged update,
reuse leaves only two entries in `errors` for the missing and oversized files.
Retrying `error` and `partial` selects five attachments. Two fail before extraction,
three reach the extractor and none recover. Verify the target state and required
text before declaring success.

### Search provenance

`build_context` JSON includes saved index information in `index` and actual
metadata candidates and full-text scope in `search_scope`. A `null`
`fulltext_citekeys` means the whole index; an array lists selected papers, and an
empty array means no papers. `fulltext_scope: "not_searched"` means an explicit
metadata condition found no candidates. Existing metadata candidate limits still
apply; the recorded scope does not imply complete coverage of relevant papers.
Each citation includes saved `content_hash` (attachment SHA-256),
`indexed_bib_hash` and `index_generation`. Metadata-only results have a `null`
`content_hash`. ZIP chunks use the outer attachment hash and retain member
locations. Retrieval, source text and generation share one SQLite snapshot.
These fields do not establish freshness of current files or verify scientific
claims.

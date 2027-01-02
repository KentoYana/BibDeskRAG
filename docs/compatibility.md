# Compatibility and index upgrades

This contract covers v0.7.0, v0.7.1 and the local v0.7.2 candidate. See the [dependency audit](dependency-audit.md)
for the Python constraints and the Homebrew wheel set. The first stable
v1.0 release remains subject to the release gates below.

## v0.7.2 candidate migration from v0.7.1 (unreleased)

- Keep the same Python range (3.11+) and schema 3. The first explicit update
  re-extracts PDFs (revision 3) and ZIPs. Reuse unrelated unchanged attachments.
  Existing configuration files need no edits. Older versions reject new
  extraction keys, so keep the previous configuration if testing a downgrade.
- Each primary worker now has [resource limits](index-status-retry.md#english).
  A completed update may record `timeout` or `resource-limit`. Check
  `remaining_issues` before assuming completeness. Even verbose mode bounds
  worker log samples. Configuration changes affecting only execution budgets,
  including the optional recovery cap, do not automatically retry attachments.
- [Recovery](pdf-recovery.md#english) is disabled by default. Schema 3 stores
  recovered chunks with internal source type `pdf-pdftotext`. Current APIs
  return `source_type=pdf` and add `extraction_method` on PDF hits and citations.
  Older readers may show the internal type and lack page-opening shortcuts.
  Chunk IDs can change after re-extraction. Keep the content hash, physical page,
  path and index generation with each citation.
- Run `tools/validate_pdf_upgrade.py --old-python PATH --app-python PATH`
  with two isolated Python installations to verify a generated v0.7.1
  PDF/ZIP/CSV index. For the same-environment upgrade and reinstall test, run
  `python tools/validate_pdf_upgrade.py --candidate PATH --offline-dir CACHE`
  once per candidate wheel and sdist. Provide the public v0.7.1 sdist under
  `CACHE/baselines/`, local wheels under `CACHE/wheels/` and any additional
  dependency files under `CACHE/deps/`. The tool verifies the old archive,
  installs into a new temporary venv and runs pip offline. Only the initial
  install and forced reinstall supply the full Homebrew dependency pins.

## Public interfaces

- CLI operations use the option syntax introduced in v0.3.0. Former positional
  subcommands are rejected with migration guidance. Human text is for people;
  integrations should request JSON. Information/help operations need no user state.
- Configuration selection is explicit `--temp PATH`, then
  `BIBDESK_RAG_CONFIG`, then the saved selection, then the default config.
  An invalid explicit selection is an error, never a reason to silently fall back.
  `--config use/create` changes the saved selection; `--temp` does not.
- MCP is stdio JSON-RPC, tools only, read-only. Existing tool names and argument
  bounds remain supported. Protocols 2025-06-18, 2025-03-26 and 2024-11-05 are
  negotiated by initialization. The hidden server-only `--config PATH` spelling
  remains compatible; new registrations use no arguments or `--temp PATH`.
- JSON and MCP may gain fields. Consumers must ignore unknown result fields.
  Removed/renamed fields, changed meanings, tightened accepted inputs, or changed
  defaults that alter existing operations require migration documentation.
  Before v1.0 these changes require an explicit minor-version migration note;
  from v1.0 they require a major release, with deprecated interfaces documented
  for at least one stable minor release before removal.
- MCP tool failures keep `isError=true` and the existing textual `error`.
  Binding failures additionally provide `error_code`; CLI stderr includes the
  same bracketed code. Codes are `library_mismatch`,
  `library_identity_missing`, and `index_incomplete`. Other diagnostic text
  is descriptive and should not be parsed as a stable code.
- Context `truncated` includes both source truncation and budget truncation.
  `source_truncated` and `budget_truncated` identify the cause per result;
  `budget_exhausted` only reports insufficient total context space.

## Library identity and recovery

All production SQLite entry points compare the stored canonical bibliography
path with the selected configuration. Ordinary source edits keep that identity;
equal content at a different path does not. Read operations hold one SQLite
snapshot through identity checking and retrieval. Context assembly also holds a
snapshot when called directly with SQLiteSearch, without ending an existing
caller transaction.

Writers inspect existing databases read-only before opening for writes or
changing permissions, then recheck under a write transaction. A new/zero-byte
database or an initialized, empty index without settings can resume its first
build. A populated index missing its binding cannot be adopted automatically.
An empty bound index without a completed build can be updated, but cannot be
queried as if it were complete.

After moving or renaming a bibliography, retain the old database for inspection.
Explicitly create a new configuration with the moved bibliography and a fresh
data directory:

```sh
bibdesk-rag --config create /absolute/new-config.toml --bib /absolute/moved.bib --data-dir /absolute/new-index-directory
bibdesk-rag --temp /absolute/new-config.toml --index update
```

This is the supported explicit reassociation procedure: rebuild derived data in
a new database, then select the new configuration. Do not manually replace
`settings.bib_path`, reuse the old database path, or alter attachment references.
If a move invalidated relative attachment paths, resolve that separately in
BibDesk. This application never rewrites the bibliography.

## Processing versions

- Schemas 1 and 2 remain readable. An explicit update or rebuild migrates
  either to schema 3 transactionally.
  Schema migration, metadata, chunks and vectors share one commit.
  Older applications need schema 3 support to read the upgraded index.
  Keep a closed-database backup when a reversible downgrade is needed.
- `settings.extraction_versions` stores per-format parser/policy versions.
  Changes to parsing, chunking, provenance, or a dependency that changes output
  must bump affected entries in `extractors/formats.py`. ZIP is retried whenever
  any member parser version changes. Unchanged other formats are reused.
  Whole-extractor changes bump every affected format.
- `LEGACY_EXTRACTION_VERSIONS` is the frozen v0.5.0 baseline and must not be
  edited to match future parser versions. Pre-versioned indexes use this
  baseline; the prior office/iWork revision still controls first-time retries
  for newly supported formats and ZIPs.
- `settings.normalization_revision` versions lexical normalization. Bump
  `normalization.NORMALIZATION_REVISION` for changes to matching normalization.
  Missing/changed versions refresh paper search fields, chunk search fields and
  their FTS entries in the transaction, retaining raw evidence and chunk IDs.
  They do not force unchanged attachment parsing or semantic model downloads.
  Semantic preprocessing has its separate model signature/content hashes.
- `rebuild` refreshes metadata search fields even when source fingerprints are
  equal. Unsupported future schemas and unrelated databases are refused.
  Unexpected failures/interruptions roll back; ordinary per-attachment extraction
  failures retain the existing documented error/partial handling.

## Release gates and evidence

The package workflow runs on PRs and tags. It builds/installs wheel and sdist,
executes package smoke, and runs the pinned validation-only MCP SDK against both
installed packages. All nine tools are exercised; semantic search is tested
through its disabled error without downloading a model. Fake-backend semantic
success and model-unavailable cases remain in the unit tests. This is not a
claim of real-model SDK interoperability in hosted CI.

`check_release.py` compares pyproject, archive metadata and literal runtime
versions without executing archive code; tag builds additionally require an exact
`v<version>` tag. SDK validation compares installed metadata, runtime, CLI and
MCP serverInfo versions and checks response bounds, argument errors and hashes.

The package workflow installs three released wheels in separate environments.
Each pin includes the public URL and SHA-256. Both the candidate wheel and
sdist must read each generated index before updating it, preserve legacy MCP
arguments and protocol, retain logical data, verify source, configuration and
selection hashes, and detect a subsequent change to the attachment.

- [v0.6.0](../tools/requirements-upgrade-migration.txt) predates the table revision.
  The first update must refresh the CSV once and the next must reuse it.
- [v0.7.0](../tools/requirements-upgrade-baseline.txt) already uses the current
  table revision. Both updates must reuse the unchanged CSV.
- [v0.7.1](../tools/requirements-upgrade-pdf.txt) must also reuse that CSV.
  The separate offline PDF test above covers the PDF and ZIP revision change.

Synthetic schema-1 migration and rollback tests cover schema upgrades separately.

Before publishing v1.0, require successful hosted CI for the candidate commit,
review migration notes and changed dependencies/licenses, and compare the
published artifacts with the tested SHA256SUMS. Those publication-time gates
cannot be marked complete solely by a local run.

| Environment / interface | Evidence / status |
| --- | --- |
| macOS arm64 / pyenv Python 3.14.11 | Local development interpreter, see [historical validation](python314-validation.md) and [earlier P0 tests](p0-validation.md) |
| Linux/macOS × Python 3.11–3.14 | [All eight jobs passed for d5bd589](https://github.com/KentoYana/BibDeskRAG/actions/runs/53106576527) |
| macOS arm64 / Homebrew Python 3.14.11 | [Fresh install and local revision upgrade](homebrew-validation.md) passed for `d5bd589`, including reuse of indexes created by public v0.7.0 |
| Intel Mac hardware | Not locally verified; no hardware claim follows from the CI OS name |
| Official MCP SDK 2.3.0 | [Validation tool](../tools/validate_mcp_sdk.py), separate pinned environment |
| Actual Codex client | [Earlier connection evidence](mcp-validation.md), [seven-tool evidence](semantic-validation.md); current P0 build not retested in a live user session |
| BibDesk references / attachment formats | [Format support and partial-coverage limits](file-formats.md), generated fixtures only for this change |
| OCR / remote APIs / automatic model downloads | Outside the ingestion/retrieval contract |

## 日本語

**未公開のv0.7.2候補への移行**　設定形式とスキーマ3を維持します。
明示的な初回更新ではPDFとZIPを再抽出するため、チャンクIDが変わる場合があります。
新しい制限で timeout や resource-limit が記録されることがあります。
更新後は未解決件数を確認し、必要に応じて[対象を指定して再試行](index-status-retry.md)してください。
[ページ補完](pdf-recovery.md)の既定は無効です。旧版は新しい設定キーに対応せず、
補完したページを内部形式のまま表示する場合があります。

ライブラリ照合・contextの読み取りスナップショット・抽出/正規化の版管理と
正式版間の更新検証を追加しました。原本BibTeX、添付、既存の添付参照は変更しません。
通常の編集は同じライブラリとして扱い、移動・改名や内容が同じ別パスは自動採用しません。
移動時は上記の手順で新しい設定と別の索引ディレクトリを明示的に作り、
派生索引だけを再作成します。識別情報を失った既存索引も保持して調査します。

既存のCLI・9つのMCPツール・設定優先順位を維持し、JSONの追加フィールドは
読み飛ばせる契約とします。contextは原文抜粋の短縮と全体の文字数不足を区別します。
方式変更は対象形式の版または正規化版を更新し、必要な派生データだけを
トランザクション内で更新します。元の抽出文・出典・正常な差分再利用を保持します。

SDKは検証専用環境に固定し、意味検索は無効時の応答を確認します。
実モデルでは別途、[Homebrew更新試験](homebrew-validation.md)で生成書誌を使い、
日英8問の検索順位とベクトルの再利用を確認しました。実ライブラリでの品質・性能と
現行候補の実Codex接続は未検証です。
v1.0公開前には現行コミットのホストCI、Homebrew検証、実配布物のSHA照合が必要です。

## Additive index diagnostics / 索引診断の追加

The eighth tool, read-only `get_index_status()`, preserves existing tool
arguments. Context results add saved hashes, index generation and
actual search scope. Older indexes report a null generation until an explicit
successful update. Selective retry is CLI-only. See [the contract](index-status-retry.md).

既存ツールの引数を保ち、8つ目に読み取り専用の `get_index_status()` を追加しました。
contextに保存済みハッシュ・索引世代・実際の検索範囲を追加します。古い索引の世代は
明示的な更新成功までnullです。選択的再試行はCLI専用です。[仕様](index-status-retry.md)を参照してください。

## Table provenance storage / 表セル出典の保存

Schema 3 adds cell spans without changing existing MCP arguments. Explicit updates
migrate schema 1/2 transactionally and refresh table/ZIP extraction once. Legacy
reads do not migrate the index; schema-3-incompatible older applications cannot
open it after update. See [table provenance](table-provenance.md).

schema 3でセル範囲を追加し、既存MCP引数を維持します。明示的な更新でschema 1/2を
移行し、表・ZIPを一度再抽出します。読み取りでは移行しません。更新後はschema 3に
未対応の旧版では開けません。[表セル出典の仕様](table-provenance.md)を参照してください。

## Context scopes / Contextの検索範囲

The new optional build_context scope defaults to all, preserving two-stage paper
rankings. Fulltext is explicit and respects selectors. MCP callers passing both
citekeys and metadata_query now receive their intersection instead of silently
ignoring metadata_query. The CLI retains its previous rejection of that combination.
Scope diagnostics are additive. See [the scope contract](context-search.md).

build_contextの任意引数scopeは既定allで、従来の文献順位を維持します。fulltextは
明示的に指定し、対象条件を尊重します。MCPでcitekeysとmetadata_queryを併用した場合、
metadata_queryを無視せず共通部分を使います。CLIの併用拒否は維持します。
範囲診断は追加フィールドです。[仕様](context-search.md)を参照してください。

## Saved-paper similarity / 保存済み文献の類似検索

The ninth read-only MCP tool, similar_papers, shares CLI/GUI ranking and filters.
It uses only saved compatible paper vectors; no model/NumPy is loaded and no
schema migration or dependency change is introduced. See [the contract](similar-papers.md).

9つ目の読み取り専用MCP similar_papersはCLI/GUIと順位・フィルタを共有します。
保存済みの互換ベクトルだけを使い、モデル・NumPyの読み込みやスキーマ移行・依存変更は
行いません。[仕様](similar-papers.md)を参照してください。

# PDFのページ補完 / PDF page recovery

## 日本語

### 使用条件と再抽出

一次抽出はpypdf 7.4.2です。通常は補完を行いません。手元に別途導入した
[Poppler](https://poppler.freedesktop.org/) の `pdftotext` を使う場合は、
信頼できる版か確認し、設定の既存の `[extraction]` に次の1行を加えます。

```toml
pdf_recovery_pages = 8
```

0は無効、1〜32は添付ごとの試行ページ数です。設定の変更だけでは保存済みの
添付は再抽出されません。更新前に対象のIDと状態を確認し、必要な添付を選んでください。

```sh
bibdesk-rag --paper attachments Example2025 --format json
bibdesk-rag --index update --retry-attachment 12 --format json
bibdesk-rag --paper search Example2025 --scope metadata --format json
bibdesk-rag --paper search "proof" --scope fulltext --citekey Example2025 --format json
```

通常の差分更新も実行します。v0.7.1からの初回更新はPDFの抽出版が2から3に
変わるため、選択した添付のほかにPDFとZIPを一度再抽出します。補完をやめて
一次抽出だけに戻すには、0に設定して対象を再抽出します。

### 対象と上限

- BibDeskから直接リンクされたPDFだけが対象です。ZIP内のPDFは一次抽出だけを行い、
  メンバー名と物理ページを保持します。権限の必要な暗号化PDFは解除しません。
- pypdfがそのページの抽出を中止したとき、複数の埋め込みフォント定義
  (`font-conflict`) とストリーム当たりのトークン上限 (`token-limit`) だけを対象にします。
  文字なし、展開制限、他の例外、正常ページ、文書全体での失敗は対象外です。
  pypdfの上限を緩和せず、OCR・モデル取得・外部送信を行いません。
- 一次ワーカー終了後、親が該当する物理ページを昇順で1回ずつ指定します。
  `/opt/homebrew/bin`、`/usr/local/bin`、`/usr/bin` の順に実行可能な
  `pdftotext` を探し、読み取り専用のPDFを標準入力で渡します。実行ファイルの
  自動取得、シェル実行、作業ディレクトリやPATHからの選択はしません。
  出力は1ページに限定しますが、Popplerは文書の構造や共有リソースも読みます。
- 1ページ5秒・256 MiB・標準出力と標準エラー合計1 MiBまで、補完全体は30秒までです。
  [一次抽出のメモリ制限と添付の残り時間](index-status-retry.md)が厳しければそちらを適用します。
  macOSのRSS監視には測定の合間の瞬間的な超過を防ぐ保証がありません。
  追加チャンク本文は重複部分も含めてUTF-8で4 MiBまでとし、一次出力の残り予算と
  `max_chunks` も守ります。ページ全体が収まらなければそのページの追加を見送ります。

### 出典と診断

CLIとMCPの検索、チャンク取得、引用では `source_type` は `pdf` のままです。
`extraction_method` は通常 `pypdf`、補完箇所では `pdftotext` です。
`page_start` と `page_end` はPDF先頭を1とした物理番号です。
`extraction_warning` には補完理由と確認事項を、添付の `error_message` には
未取得ページも含む診断を残します。補完しても状態は `partial` です。
`stderr warning` は外部プログラムの診断出力あり、`U+FFFD` は置換文字ありを示します。
TSVの単語を空白でつなぐため、段組みの読順や数式、記号、空白は原本と照合してください。

未導入、異常終了、制限超過、空出力、ページ番号の不一致では、そのページを採用しません。
既存の正常ページを保持し、どのページでも本文を取得できなかった添付は `no_text` になります。
後から再試行する場合は添付IDまたは `--retry-status partial` と
`--retry-status no_text` を使います。一次抽出自体の停止は `timeout` または
`resource-limit` で区別します。

## English

### Enable and retry

The primary parser is pypdf 7.4.2. Recovery is off by default. To use a trusted,
separately installed [Poppler](https://poppler.freedesktop.org/) executable,
set `pdf_recovery_pages = 8` under the existing `[extraction]` table. Zero disables
recovery. Integers 1–32 cap the number of attempts per attachment. Changing the
cap preserves the cache. Inspect the attachment, then retry by ID.

```sh
bibdesk-rag --paper attachments Example2025 --format json
bibdesk-rag --index update --retry-attachment 12 --format json
bibdesk-rag --paper search Example2025 --scope metadata --format json
bibdesk-rag --paper search "proof" --scope fulltext --citekey Example2025 --format json
```

The normal incremental update still runs. The first explicit update from v0.7.1
refreshes PDFs and ZIPs once because the PDF extraction version moves from 2 to 3.
To remove recovered text, disable recovery and retry the relevant attachments.

### Scope and limits

- Only directly linked PDFs qualify. ZIP members retain primary extraction and
  member/page provenance. Password-protected text remains unavailable.
- A page must fail with a conflicting embedded font definition (`font-conflict`)
  or the stream token cap (`token-limit`). Blank pages, expansion limits, other
  exceptions, successful pages and document-level failures do not qualify.
  Primary parser limits stay in force. There is no OCR, model download or upload.
- After the primary worker exits, the parent starts a separate process once per
  selected physical page in ascending order. It looks for an executable
  `pdftotext` in `/opt/homebrew/bin`, `/usr/local/bin`, then `/usr/bin`. No shell,
  PATH search or installation is involved. Poppler reads the PDF from a read-only
  standard input descriptor. It can inspect document structure and shared
  resources even though the output request covers one page.
- Each helper gets up to five seconds, 256 MiB and 1 MiB combined stdout/stderr.
  The recovery stage gets up to 30 seconds. Stricter [worker memory limits and
  remaining attachment time](index-status-retry.md#english) take precedence.
  macOS samples RSS and can miss transient spikes. Added UTF-8 chunks, including
  overlap, must fit in 4 MiB, the remaining primary output budget and
  `max_chunks`. A page is added in full or skipped.

### Reading results

CLI and MCP search, chunk retrieval and context keep `source_type=pdf`.
`extraction_method` is `pypdf` or `pdftotext`. Both page fields identify the
one-based physical page. Read `extraction_warning` with the citation and
`error_message` for the full attachment diagnostics. Recovered files remain
`partial`. A `stderr warning` indicates diagnostic output. `U+FFFD` indicates
replacement characters. TSV words are joined with spaces. Verify columns,
equations, symbols and spacing against the original.

An unavailable helper, crash, resource excess, empty output or page mismatch
leaves the page missing. Other pages remain available. Use the attachment ID
or retry `partial` and `no_text` after fixing the cause. A primary worker timeout
or resource failure is recorded separately as `timeout` or `resource-limit`.

## 生成データでの確認 / Generated validation

`.venv/bin/python tools/measure_pdf_recovery.py` runs the real workers with
small generated content streams. Only the test reader lowers the token
and decompression limits to 64 and 128 respectively. The production parser uses
its upstream defaults. [Recorded samples and SHA-256](pdf-recovery-results.json)
are from one macOS arm64 run with Python 3.14.10 and Poppler 26.12.0.
Times include worker startup and exclude indexing. RSS is sampled every 25 ms.
The OS child high-water mark was 43,696,128 bytes. This measures the largest
child process and excludes the parent.

| 生成PDF / PDF | 頁数 / Pages | 一次 / Primary | 対象 / Eligible | 補完 / Recovered | 対象未回復 / Failed | 対象外欠落 / Other missing | ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| 正常 / Normal | 1 | 1 | 0 | 0 | 0 | 0 | 159.263 |
| 混在 / Mixed | 6 | 2 | 2 | 2 | 0 | 2 | 196.242 |
| 全ページ競合 / All conflicts | 2 | 0 | 2 | 2 | 0 | 0 | 195.954 |

一次抽出3ページ、フォント競合3ページとトークン上限1ページを補完しました。
1添付で新たに本文を取得しました。混在例の展開制限と文字なしは各1ページで、
補完処理を呼び出していません。正常例も補完呼び出しは0回です。
`1 + 2 = 3`、`x ± y`、左右の列の語句、意図した置換文字と警告を確認しました。
全添付のSHA-256は不変でした。実文献や大規模処理の精度・性能は未評価です。

Three font conflicts and one token-limit page were recovered. One attachment
became searchable for the first time. The expansion-limited and empty pages
received no helper calls. The tests verify both column labels, the equation,
the ± symbol, a deliberate replacement character and the warning. Input hashes
matched. No real-library quality or scalability claim follows from these fixtures.

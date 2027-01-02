# 依存ライセンスと互換性の棚卸し / Dependency audit

## 2027-01-02 JST 未公開のセキュリティ更新 / Unreleased security update

v0.7.1 (`ce10c63`) の2件を更新しました。pipで既存のurllib3が再利用されるのを
防ぐため、requestsとhabaneroの間接依存だったurllib3も直接固定します。
Homebrewの実行時ソースは引き続き35件です。変更した2件のsdistとwheelを
PyPIのSHA-256と照合し、各組のライセンス本文の一致を確認しました。

| PyPI | 旧版 → 現行候補 | sdist SHA-256 | ライセンス |
| --- | --- | --- | --- |
| [pypdf](https://pypi.org/project/pypdf/7.4.2/#files) | 6.21.4 → 7.4.2 | `f1051628b0743fbbb547b7d2a2cfac8a66dafd038605502b8a0f5fd815ce9f59` | BSD-3-Clause |
| [urllib3](https://pypi.org/project/urllib3/2.8.1/#files) | 2.8.0 → 2.8.1 | `e7d3300530d62cdca7358781619e2d9ec169098e948ec0a2c5bef45b652f6b95` | MIT |

PyPI wheel SHA-256

- pypdf 7.4.2　`50c057d2928b337757944aff50d9da4f72666381f9f94f3684f490f1380bd3f7`
- urllib3 2.8.1　`12e17a1ecf5a4b92c85b50e43c624b039033bf0ffadb98f77cd8e53fa57b0435`

**PDF解析。** [pypdfの勧告](https://github.com/py-pdf/pypdf/security/advisories)では、
[相互参照ストリーム](https://github.com/py-pdf/pypdf/security/advisories/GHSA-5chg-c4f3-fw2p)
は7.1.1未満、CMapは[7.2.0未満](https://github.com/py-pdf/pypdf/security/advisories/GHSA-vxwm-8m4v-3m2w)と
[7.3.1未満](https://github.com/py-pdf/pypdf/security/advisories/GHSA-q6rc-4jr6-xr5p)、
[ASCII85Decode](https://github.com/py-pdf/pypdf/security/advisories/GHSA-rv89-cpj4-746j)
は7.4.2未満でメモリ枯渇の可能性があります。[名前ツリーの別件](https://github.com/py-pdf/pypdf/security/advisories/GHSA-m4fq-qgr7-wgc4)
の対象は7.2.0以上7.3.0未満で、旧6.21.4は対象外です。各勧告の発生条件は異なり、
すべての処理経路が本体から到達可能とは限りません。

**HTTP応答。** [urllib3の勧告](https://github.com/urllib3/urllib3/security/advisories/GHSA-3964-798m-7ccq)
は1.10.3以上2.8.1未満で、信頼できないサーバーから負の長さのチャンクを
受け取る場合が対象です。2.8.1は `stream()` や `read_chunked()` の経路を修正します。
`HTTPResponse.read(amt)` には [CPythonの修正](https://github.com/python/cpython/issues/150751)
も必要です。[PSFのCVE-2026-103995記録](https://github.com/CVEProject/cvelistV5/blob/main/cves/2026/103xxx/CVE-2026-103995.json)
による修正境界は3.12.17、3.13.19、3.14.11、3.15.3です。3.11系は対象に含まれます。
HTTP応答を読む処理には修正版またはベンダーが修正を移植した環境を使ってください。
本体のローカル索引化・検索にHTTP通信は不要です。開発と配布CIの指定は3.14.11です。
以下の初期検証記録は3.14.10でのオフライン試験です。

**互換性とビルド。** 両者はPython 3.10以上を要求し、本体は3.11以上を維持します。
[pypdf 7の変更](https://pypdf.readthedocs.io/en/stable/meta/CHANGELOG.html)
による暗号処理の要件（cryptography 43以上）は既存の50.0.2が満たします。
macOS arm64のpyenv Python 3.14.10で、既存のビルド用・意味検索用wheel 56件を
固定ハッシュと再照合しました。2件のsdistは既存のflit-core 3.12.0、
hatchling 1.33.0、hatch-vcs 0.5.0、setuptools-scm 10.3.4等の固定wheelを
使い、pipの隔離ビルドをオフラインで通過しました。`build-resources.json` の変更は不要です。
両成果物を含む基本35件の固定版を別venvに入れ、`pip check` と生成PDF試験8件に合格しました。
この試験はHomebrew実機導入や他のPythonバージョンでの実行を含みません。

**English summary.** The unreleased pip and Homebrew inputs pin pypdf 7.4.2
and urllib3 2.8.1. Both build offline with the existing backend lock. Python
3.11+ remains supported. For untrusted chunked responses read through
`HTTPResponse.read(amt)`, also use CPython with the CVE-2026-103995 fix.
The initial offline tests used 3.14.10, which lacks that fix. The v0.7.2
candidate pins development and packaging CI to 3.14.11. Local indexing and search need no network access.

---

## 前回の棚卸し記録 / Previous audit

2027-01-01 JST · [#33](https://github.com/KentoYana/BibDeskRAG/issues/33) ·
[v0.7.0](https://github.com/KentoYana/BibDeskRAG/tree/c387a61) → [ec43719](https://github.com/KentoYana/BibDeskRAG/tree/ec43719)

**依存の版とハッシュは現状維持。** この間に依存定義、固定ファイル、Formula、検証用SDKの変更はありません。
macOS 26.7.4 arm64、Python 3.14.10で調べた範囲では、更新が必要な依存関係の不整合は見つかりませんでした。
固定配布物で独立したライセンス本文を確認できなかった3件は、同じ版の公開元と照合しました。
その後、公開前のローカルバンドルに補足通知を収録し、tokenizersの部品表にある127件を照合しました。
最新版や既知の脆弱性の調査、法的な適合判定は含みません。

## 配布物と用途

| 対象 | 固定範囲と確認結果 |
| --- | --- |
| [本体](../pyproject.toml) | Python ≥3.11。基本の直接依存10件、ビルド用setuptools 84.2.1とwheel 0.48.0は完全固定。pipの `semantic` と `dev` は範囲指定。 |
| [基本依存](../packaging/homebrew/resources.json) | 直接10件と間接25件。キャッシュ内のソース35件のSHA-256と、[Formula](../packaging/homebrew/Formula/bibdesk-rag.rb)および導入済みv0.7.0のURL・SHA-256が全件一致。 |
| [Homebrewの別配布バンドル](../packaging/homebrew/build-resources.json) | 50パッケージ、56 wheel。SHA-256とwheel直下の配布メタデータの名前・版が全件一致。ビルド用28個と意味検索用31個のうち3個は共用。 |
| Apple Siliconの実行環境 | 基本35件＋意味検索31件の版が導入済みHomebrew v0.7.0と開発環境の双方で一致。直接依存からマーカーとextraを含めて辿った必要集合も一致。基本側には `httpx[socks]` 経由のsocksioを含む。 |
| 開発・検証 | pytest、Ruff、build、ReportLab、NumPyは `dev` の範囲内。別環境の[検証用SDK](../tools/requirements-mcp-sdk.txt)はmcpとmcp-types 2.3.0。各環境で `pip check` 合格。 |

個別の版・ライセンスは[第三者通知](../THIRD_PARTY_NOTICES.md)を参照してください。
v0.7.0の保存済みバンドルは導入済みFormulaのSHA-256と一致し、
[配布物検査](../tools/check_release.py)で全wheel、manifest、flit-coreの補足通知を照合しました。
本体のwheelとsdistには依存のwheelやモデルを同梱しません。既定モデル
`intfloat/multilingual-e5-small` の固定リビジョン `fd1525a9fd15316a2d503bf26ab031a61d056e98`
では、保存済みモデルカードの宣言はMITです。

## 固定版のライセンス照合

2027-01-01 JSTに、下記のsdist 1件とwheel 3件について、手元のSHA-256が
固定ファイルとPyPIの同版の値に一致することを確認しました。比較には配布物内の
ファイルと公開元の固定コミットを使い、取得したソースは実行していません。

- **[BibDeskParser 0.8.1](https://pypi.org/project/bibdeskparser/0.8.1/)** はMITです。
  Formulaが個別取得するsdistにはMITの宣言があり、生成された `PKG-INFO` を除く34ファイルが
  上流タグ `v0.8.1` と一致しました。タグのLICENSEには `Copyright (c) 2026, Michael Goerz`
  と許諾・免責の本文があります。sdistにはこのファイルがありません。
- **[Cython 3.2.9](https://pypi.org/project/Cython/3.2.9/)** はApache-2.0です。
  同版のsdistとタグでLICENSE.txtとCOPYING.txtが一致しました。後者は元のPyrexとCythonの変更部分を区別します。
  arm64・x86_64両wheelの [IpythonMagic.py](https://github.com/cython/cython/blob/58b8e6adc51c99c8cd5dd75db720e4aa7c051cb6/Cython/Build/IpythonMagic.py)
  は同版ソースと一致し、IPython Development Teamの著作権表示とModified BSDの参照を含みます。
  参照先の `ipython-COPYING.rst` は上流タグにあり、sdistと両wheelにはありません。
  両wheelにはLICENSE.txtとCOPYING.txtもありません。
- **[tokenizers 0.23.3](https://pypi.org/project/tokenizers/0.23.3/)** のPython版はApache-2.0です。
  [対象wheelのPyPI公開来歴](https://pypi.org/integrity/tokenizers/0.23.3/tokenizers-0.23.3-cp310-abi3-macosx_11_0_arm64.whl/provenance)
  が示すコミットで [Pythonバインディングの版](https://github.com/huggingface/tokenizers/blob/301277072263fb3830eb66eec7e47adadf76f1dc/bindings/python/Cargo.toml)
  を確認しました。wheelの `tokenizers/` 内でネイティブ拡張を除く26ファイルが同コミットと一致し、
  リポジトリ直下のLICENSEと同版sdistの `tokenizers/LICENSE` も一致しました。
  wheelはApacheの分類のみで独立した本文がありません。Rust依存の版は判定根拠に使っていません。

### 照合した原文

| 固定コミット上のファイル | SHA-256 |
| --- | --- |
| [BibDeskParser LICENSE](https://github.com/goerz/bibdeskparser/blob/c60a7afdf3112adfc50c834fe14e8cc3bd31d20b/LICENSE) | `d7a1d211e246c71013ca705bbc5cf664772445b229eb7ff42db096eb17722f90` |
| [Cython LICENSE.txt](https://github.com/cython/cython/blob/58b8e6adc51c99c8cd5dd75db720e4aa7c051cb6/LICENSE.txt) | `9568a2b155e66ac3e0ba1fd80b52b827b9460e6cf6f233125e7cbca8e206ddc3` |
| [Cython COPYING.txt](https://github.com/cython/cython/blob/58b8e6adc51c99c8cd5dd75db720e4aa7c051cb6/COPYING.txt) | `e1eb1c49a8508e8173dac30157e4a6439a44ad8846194746c424fbc3fc2b95d7` |
| [Cython ipython-COPYING.rst](https://github.com/cython/cython/blob/58b8e6adc51c99c8cd5dd75db720e4aa7c051cb6/Cython/Build/ipython-COPYING.rst) | `7ed4f3938756080d38ab3f24c1128d0281b6e7f05959ffcc6916cbf30cb03884` |
| [tokenizers LICENSE](https://github.com/huggingface/tokenizers/blob/301277072263fb3830eb66eec7e47adadf76f1dc/LICENSE) | `c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4` |

固定ファイルのライセンス欄が空の残り5件は、socksio・tomli-w・markdown-it-py・mdurlで
MIT本文、safetensorsでApache-2.0本文を確認しました。

### Homebrewの補足通知

[通知ディレクトリ](../packaging/homebrew/licenses/)には上記の原文5件、従来のflit-core通知、
下記のコンポーネント別通知の計7ファイルと [SHA256SUMS](../packaging/homebrew/licenses/SHA256SUMS) を置きました。
本体のsdistとHomebrewの別バンドルの両方に収録します。Formulaはバンドルの通知を
`share/bibdesk-rag/licenses/` に残し、Formula試験でSHA-256を検証します。
本体のwheelには従来どおりLICENSEと第三者通知を収録します。

2027-01-01に試作した `bibdesk-rag-build-wheels.tar.gz` は2回の生成でバイト一致しました。
SHA-256は `026b0ab7d61cd0eee8e6382e3f54b6ccdd2329aebeda252c57f6efb639ee713b` です。
保存済みv0.7.0の56 wheel、manifest、flit-core通知は全件バイト一致し、
追加分は6ファイルとチェックサム一覧です。公開版の差し替えは行っていません。
リリース時には配布する実ファイルのハッシュを使います。

### tokenizersのネイティブ依存

[コンポーネント別通知](../packaging/homebrew/licenses/tokenizers-0.23.3-components.txt)の冒頭に
名称、版、部品表上の区分、ライセンス式、配布元、対応する本文番号を載せました。
対象はApple Silicon版wheelのCycloneDX 1.5で、ルートのPythonパッケージを除く127件です。
同名別版を区別し、`required` 119件と `excluded` 8件をすべて収録しました。

| 照合 | 結果 |
| --- | --- |
| 版とハッシュ | [公開元のCargo.lock](https://github.com/huggingface/tokenizers/blob/301277072263fb3830eb66eec7e47adadf76f1dc/bindings/python/Cargo.lock)と同版sdistのlockが一致。登録済み126件は取得したcrate、部品表、lockのSHA-256がすべて一致。 |
| パス依存 | Rust版 `tokenizers 0.23.2` はPython版0.23.3のsdist内のCargo.tomlとLICENSEで確認。独立したcrateのハッシュはありません。 |
| 宣言 | 全127件のCargo.tomlと部品表のライセンス式が一致。旧式の `/` は `OR` として比較し、空白を正規化。 |
| 本文と表示 | 125件のcrateとパス依存には通知ファイルがあり、残る1件は上流の固定コミットで補完。同一の本文をまとめ、ソース内の個別表示も含めて155種類の本文・表示を収録。 |

独立した本文がなかった [defmt-parser 1.0.0](https://crates.io/crates/defmt-parser/1.0.0) は、
配布物の `.cargo_vcs_info.json` からコミットを特定し、`Cargo.toml.orig` と `src/lib.rs` を照合しました。
そのルートの [MIT](https://github.com/knurling-rs/defmt/blob/4a8cdb44891ed57b8ff5a023b6bec7137c48708f/LICENSE-MIT) と
[Apache-2.0](https://github.com/knurling-rs/defmt/blob/4a8cdb44891ed57b8ff5a023b6bec7137c48708f/LICENSE-APACHE)
は、同じ部品表のdefmt 1.1.1の原文とバイト一致しました。

対象の `tokenizers.abi3.so` では静的なシンボル確認でOniguruma、esaxx、saisxxを確認し、
各ソースの個別通知も収録しました。ほかにUnicode関連、PyO3、Rustのnumpy、
futures-channel、minimal-lexical、ndarrayの文書例などの表示を含みます。
部品表の区分だけで最終バイナリへのリンク有無は確定できないため、除外対象や文書例も含む範囲です。
別のwheelや、部品表にないコードまで網羅したとする判定は行っていません。

### オフラインでの再照合

対象wheelは `.build-wheels/` に置き、別の作業ディレクトリに
[同版のsdist](https://pypi.org/project/tokenizers/0.23.3/#files) と
上記一覧の126件の `crates/<name>-<version>.crate` を用意します。
環境変数 `sources` でその作業ディレクトリを指定し、リポジトリのルートで実行します。

```sh
.venv/bin/python tools/tokenizers_notices.py --sources "$sources" |
  cmp - packaging/homebrew/licenses/tokenizers-0.23.3-components.txt
(cd packaging/homebrew/licenses && shasum -a 256 -c SHA256SUMS)
```

[生成スクリプト](../tools/tokenizers_notices.py)は通信、展開先への書き込み、依存の実行を行いません。
個別通知は同じ本文をまとめ、表示用に行末の空白と改行を整えています。
版変更時は対象ハッシュ、補完元、ソース内の表示箇所を見直してから再生成してください。

xlrdの旧謝辞、olefileのPIL由来通知、MPL対象、lxmlや数値計算ライブラリ等の同梱物は
引き続き上流の個別通知を参照してください。

## 互換性と更新時の判断

- 基本35件のうち34件の `Requires-Python` は3.11.0、3.12.0、3.13.0、3.14.1、3.14.10を許容します。
  pylatexenc 2.11は未宣言です。[通常CI](../.github/workflows/test.yml)はmacOSとUbuntuの
  Python 3.11〜3.14で `.[dev]` を解決します。pipが選ぶ間接依存はHomebrewと異なる場合があります。
- Homebrewの意味検索はmacOS 14以降のarm64、Python 3.14向けです。31個のwheelタグは検証機と一致し、
  3.14.10を除外する宣言はありません。mpmath 1.3.0は未宣言です。NumPy 2.5.4とSciPy 1.18.1は
  Python ≥3.12、NetworkX 3.7は ≥3.12 かつ ≠3.14.1 を要求します。この固定構成は3.11や3.14.1に流用できません。
  pipの `[semantic]` での別版解決やIntel Macでの推論は今回未検証です。
- 開発用editable環境はソースが0.7.0、配布メタデータが0.6.0でした。
  `Requires-Dist` は公開版0.7.0と同じです。開発環境を変更せず、版の照合には別のクリーン環境を使いました。
- [旧版更新試験](../tools/validate_upgrade.py)では、[v0.6.0](../tools/requirements-upgrade-migration.txt)
  からは表の仕様変更により初回だけCSVを再抽出し、[v0.7.0](../tools/requirements-upgrade-baseline.txt)
  からは初回から再利用することを確認します。[配布物のCI](../.github/workflows/package.yml)は
  両ケースをsdistとwheelで検証します。[索引互換性](compatibility.md)も参照してください。
- 抽出結果が変わる更新では対象形式の処理版とZIP再試行を確認します。SentenceTransformers、
  Transformers、PyTorchの版は[モデルの識別情報](../src/bibdesk_rag/embeddings.py)に含まれます。
  更新時は保存ベクトルの再利用条件と[検索品質・性能](search-benchmark.md)を再検証します。

## ローカル検証

本体の版は0.7.0のままです。公開版と今回のビルドは分けて検証しました。
パッケージはローカルキャッシュから導入し、テストには生成した書誌と添付だけを使いました。

### 補足通知の追加後

- 実モデルのオフライン試験を含むpytest 757件、Ruff、差分チェックに合格しました。
  生成fixtureで本文の欠落、改変、重複、リンク、Cargo.lockやwheelのハッシュ不一致を検出しました。
- [配布物検査](../tools/check_release.py)でsdistと別バンドルの全7件とSHA256SUMSを照合し、
  tokenizersの対象wheelとコンポーネント別通知の対応を確認しました。クリーン環境に導入した
  sdistとwheelの両方で `pip check`、package smoke、MCP SDK検証に合格しました。
- 生成したローカルFormulaのRuby構文と `brew style` を確認し、通知の配置処理をHomebrewの
  `Pathname#install` で一時ディレクトリに対して試しました。配置先で7件のSHA-256が一致しました。
- その後、[ローカルFormulaの新規導入と更新](homebrew-validation.md)（`d5bd589`、
  `0.7.0` → `0.7.0_1`）でも両方のkegで補足通知7件とSHA256SUMS、実行時依存66件の版が
  一致しました。アプリ版は0.7.0のままです。公開時には配布する版とハッシュで再検証します。

### 棚卸し時点（20c760b）

| 検証 | 結果 |
| --- | --- |
| pytest・Ruff | 保存済みモデルをオフラインで使うテストを含め717件成功。Ruff合格。 |
| sdist・wheel | 標準venvに個別導入。両方で `pip check` と [package smoke](../tools/package_smoke.py) 合格。両配布物のLICENSEと第三者通知は作業ツリーとバイト単位で一致。 |
| [MCP SDK](../tools/validate_mcp_sdk.py) | 両環境で9ツール、応答上限、原本・索引等のハッシュ保持、配布メタデータ・CLI・サーバー間の版一致を確認。意味検索は無効時の応答を確認。 |
| 公開版からの更新 | 両環境でv0.6.0からはCSVを一度再抽出。v0.7.0からは未変更CSVを初回から再利用。後者は一時コピーで初回の期待値を抽出0・再利用1に変更して検証。どちらも更新前の読み取り、旧MCP引数、変更後の再抽出に合格。 |
| pipの意味検索依存 | ローカルのwheelだけを候補に `pip install --dry-run --ignore-installed` で依存を解決。全66件の版と意味検索用31 wheelのSHA-256が固定値と一致。 |

この時点のHomebrew検証は既存の導入環境と保存済みバンドルを対象としました。

## English summary

No pin changes are proposed. The local base sources (35) and offline wheels (56)
matched their locks. The installed Apple Silicon environment matched all 66 runtime
versions. Verified upstream texts cover BibDeskParser 0.8.1 (MIT), Cython 3.2.9
(Apache-2.0, Pyrex terms and a separate IPython BSD-3-Clause notice) and
tokenizers 0.23.3 (Apache-2.0). The local bundle includes the reviewed texts
and notices for all 127 CycloneDX components, including eight marked excluded.
The inventory does not prove that each component is linked. The fixed semantic set
targets Python 3.14 on macOS 14+ arm64 and excludes Python 3.14.1. The pip extras
use version ranges. [Local Homebrew installation and upgrade](homebrew-validation.md)
verified all seven notices and 66 runtime versions in both kegs on Python 3.14.11.
This inventory covers local artifacts and declared constraints.
It does not assess vulnerabilities or establish legal compliance.

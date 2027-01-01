# 依存ライセンスと互換性の棚卸し / Dependency audit

2027-01-01 JST · [#33](https://github.com/KentoYana/BibDeskRAG/issues/33) ·
[v0.7.0](https://github.com/KentoYana/BibDeskRAG/tree/c387a61) → [ec43719](https://github.com/KentoYana/BibDeskRAG/tree/ec43719)

**依存の版とハッシュは現状維持。** この間に依存定義、固定ファイル、Formula、検証用SDKの変更はありません。
macOS 26.7.4 arm64、Python 3.14.10で調べた範囲では、更新が必要な依存関係の不整合は見つかりませんでした。
固定配布物で独立したライセンス本文を確認できなかった3件は、同じ版の公開元と照合しました。
配布物への補足通知の同梱とネイティブ依存の個別確認は別途必要です。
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

### 再配布に向けた残件

- 今回は上流本文の照合まで行い、配布バンドルは変更していません。Cythonとtokenizersのwheelを
  再配布する際は補足通知を[既存の仕組み](../tools/bundle_build_resources.py)で
  `packaging/homebrew/licenses/` から取り込み、wheelを原形で保持してバンドルを再生成し、SHA-256を更新します。
  Formulaが個別取得するBibDeskParserを含む環境を再配布する際は、MIT本文と著作権表示の収録先も確認します。
- tokenizersのwheel内のCycloneDXには127コンポーネントが記載されています。
  例として `numpy 0.29.0`（Rustクレート）はBSD-2-Clause、`unicode-ident 1.0.24` は
  `(MIT OR Apache-2.0) AND Unicode-3.0` です。バイナリに含まれる範囲と個別の通知は未照合です。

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
- [旧版更新試験](../tools/validate_upgrade.py)は[v0.6.0を固定](../tools/requirements-upgrade-baseline.txt)し、
  表の仕様変更による初回CSV再抽出を期待します。v0.7.0からは初回から再利用を期待するため、
  CIに追加する際は両ケースを区別します。[索引互換性](compatibility.md)も参照してください。
- 抽出結果が変わる更新では対象形式の処理版とZIP再試行を確認します。SentenceTransformers、
  Transformers、PyTorchの版は[モデルの識別情報](../src/bibdesk_rag/embeddings.py)に含まれます。
  更新時は保存ベクトルの再利用条件と[検索品質・性能](search-benchmark.md)を再検証します。

## ローカル検証

本体の版は0.7.0のままです。公開版と今回のビルドは分けて検証しました。
パッケージはローカルキャッシュから導入し、テストには生成した書誌と添付だけを使いました。

| 検証 | 結果 |
| --- | --- |
| pytest・Ruff | 保存済みモデルをオフラインで使うテストを含め717件成功。Ruff合格。 |
| sdist・wheel | 標準venvに個別導入。両方で `pip check` と [package smoke](../tools/package_smoke.py) 合格。両配布物のLICENSEと第三者通知は作業ツリーとバイト単位で一致。 |
| [MCP SDK](../tools/validate_mcp_sdk.py) | 両環境で9ツール、応答上限、原本・索引等のハッシュ保持、配布メタデータ・CLI・サーバー間の版一致を確認。意味検索は無効時の応答を確認。 |
| 公開版からの更新 | 両環境でv0.6.0からはCSVを一度再抽出。v0.7.0からは未変更CSVを初回から再利用。後者は一時コピーで初回の期待値を抽出0・再利用1に変更して検証。どちらも更新前の読み取り、旧MCP引数、変更後の再抽出に合格。 |
| pipの意味検索依存 | ローカルのwheelだけを候補に `pip install --dry-run --ignore-installed` で依存を解決。全66件の版と意味検索用31 wheelのSHA-256が固定値と一致。 |

Homebrewは既存の導入環境と保存済みバンドルを確認しました。今回のビルドによる
Formulaの新規導入・更新試験は、公開前検証に残ります。

## English summary

No pin changes are proposed. The local base sources (35) and offline wheels (56)
matched their locks. The installed Apple Silicon environment matched all 66 runtime
versions. Verified upstream texts cover BibDeskParser 0.8.1 (MIT), Cython 3.2.9
(Apache-2.0, Pyrex terms and a separate IPython BSD-3-Clause notice) and
tokenizers 0.23.3 (Apache-2.0). Supplemental notices have not been added to the
bundle. Native component notices still need review. The fixed semantic set
targets Python 3.14 on macOS 14+ arm64 and excludes Python 3.14.1. The pip extras
use version ranges. This inventory covers local artifacts and declared constraints.
It does not assess vulnerabilities or establish legal compliance.

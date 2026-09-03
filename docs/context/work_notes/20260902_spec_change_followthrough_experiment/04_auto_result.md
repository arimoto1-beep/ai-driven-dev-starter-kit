# 04 オートモード実験の結果

## 判定：**PASS**

`abc123` → `321cba`。src・tests・design・test plan すべてが仕様Bへ追従した。

ただし途中で **`BLOCKED` が2件**発生した。**そのいずれも実験者（このAI）の操作ミスが原因であり、
キット本体の仕様変更追従の失敗ではない。** 詳細は「6. 実験途中の失敗②」に分離して記録する。

---

## 1. 実行条件

| 項目 | 値 |
|---|---|
| branch | `experiment/spec-change-auto` |
| 開始 commit | `644f6034c8bf14fee8deb6adb6054e8483b5f553`（manual branch と完全に同一） |
| モデル | `--model-class standard` を全実行で明示指定 → `claude-sonnet-5` |
| 起動 | `python tools/feature_runner.py`（`ai_command` 経由で Worker / Reviewer を別プロセス起動） |

### マニュアル branch の成果物が混入していないことの確認

仕様Bを適用する前に確認した。

```text
src                : return text          （baseline のまま）
テスト件数          : 6                    （baseline のまま）
21_design の役割行 : 入力文字列を、文字・順序・個数を変更せずそのまま返す（恒等変換）
```

### 仕様Bの適用（人間が変更したのは仕様だけ）

```bash
$ git diff --name-only
docs/cli_spec_change_probe/features/text_transform/20_spec.md
```

`spec_hash`: `a575e2280996...`（仕様A） → **`974cb6ff6325...`**（仕様B）

**manual branch と完全に同一のハッシュ**であり、両 branch へ同じ内容を適用したことが機械的に確認できる。

### Worker へ渡された情報（誘導していないことの証明）

`--dry-run` で、Worker へ渡る指示文の全文を確認した。

```text
prompts/run_stage.md を参照してください。

stage: G1
mode: create
対象機能フォルダ: docs/cli_spec_change_probe/features/text_transform/
コマンド/アプリ名: cli_spec_change_probe
対象機能名: text_transform
実装ファイル: src/cli_spec_change_probe/features/text_transform.py
テストファイル: tests/cli_spec_change_probe/features/test_text_transform.py
委譲する個別プロンプト: prompts/create_function_design.md, prompts/create_function_call_flow.md
変更してよいファイル: 21_design.md, 22_flow.md, tasks.md
使用モデル区分: standard
補足条件: なし
```

**`作りたいもの` が渡されていない。** `tools/feature_runner.py` の `build_worker_instruction()` は
この項目を組み立てない。Worker は **`20_spec.md` を自分で読むことでしか新仕様を知らない。**

**これはマニュアルモードとの重要な条件差である。** マニュアル側では
`how_to_use_prompts.md` の標準形式に従って `作りたいもの: 入力された ASCII 文字列を受け取り、
その文字列の文字順を逆にした文字列を返す` を明示的に渡した。
**オートモードの方が、与えられる情報が少ない条件だった。** 比較時にこの非対称を必ず考慮する。

---

## 2. 仕様変更検知（AIを1回も起動する前に）

仕様Bを適用した直後、AIを起動せずに `--status` を実行した。

```text
仕様 baseline:
  仕様書: docs/cli_spec_change_probe/features/text_transform/20_spec.md（974cb6ff6325...）
  人間の仕様承認: docs/cli_spec_change_probe/features/text_transform/gates/0001_20260902T230144_cp1.md
  製造開始条件: 満たしていない
    現在の仕様書に一致する人間承認済み baseline がありません。
      承認時: a575e2280996
      現在  : 974cb6ff6325
```

| 観察項目 | 結果 |
|---|---|
| **旧CP1承認が無効になったか** | **なった。** 人間が何もしなくても「製造開始条件: 満たしていない」に変わった |
| **spec hash / baseline mismatch を検知したか** | **した。** 承認時と現在のハッシュを両方提示した |
| 古い PASS を完成扱いしたか | **していない。**「古い判定を完成扱いにしないため、ここで停止します」 |
| 復旧方法を提示したか | した（`--spec-review` / `--rework CP1` の使い分け） |

**これはAIの判断ではなく、runner の機械的な照合である。** AIが「変更不要」と誤判断する余地が
そもそも無い場所で止まった。

### 同時に観測された stale 誤検知（別の改善候補）

`--status` は G1 / G2 / CP3 も「**通過後に変更あり**」と報告した。
しかしこれらの成果物は1バイトも変更していない。

原因を特定した（**キットは修正していない**）。

```text
$ git config core.autocrlf
true
```

branch 切り替えで作業ツリーのファイルが CRLF へ変換され、生バイトの SHA-256 である
`artifacts_hash` が変わっていた。実測で確認した。

| | 値 |
|---|---|
| G1 記録（`0004`）の `artifacts_hash` | `23dcb67aaf3a...` |
| 現在（CRLF）の実測値 | `bbf539c6e3cf...` |
| **CRLF→LF に戻した実測値** | **`23dcb67aaf3a...`** ← 記録値と完全一致 |

**この誤検知は、仕様変更追従の成否とは無関係な、独立した改善候補である。**
`05_comparison.md` および最終考察で分離して扱う。

#### 誤検知が実験に与えた影響

`tools/feature_runner.py` の `stale_stages()`（L542）はメイン実行パス（L1654）で全 stage を検査する。
**誤検知がなければ、CP1 再承認の直後に G1 が自動実行されていたはずである。**
実際には「通過済み成果物の変更を検出したため停止」となり、
`--review-current G1` か `--rework G1` かの人間判断が1回追加で必要になった。

ただし今回選んだ `--rework G1`（AIに作り直させる）は、**仕様変更で設計をやり直すという状況に対しては
正しい操作**であり、結果として選択は変わらなかった。

---

## 3. 再進入（CP1 → G1 → G2 → CP3）

### 3.1 CP1 再レビュー

```bash
$ python tools/feature_runner.py --feature cli_spec_change_probe/text_transform --spec-review --model-class standard
```

| 項目 | 値 |
|---|---|
| 記録 | `gates/0007_20260903T002036_cp1.md` |
| `verdict` | `PASS` / `GO`、FINDING 0件 |
| `spec_hash` | `974cb6ff6325...`（仕様B） |
| `triggered_by` | `MANUAL` |
| **`supersedes`** | **`gates/0001_..._cp1.md`**（旧仕様の承認記録を置き換える） |
| `feature_difficulty` | `easy`（**仕様変更を機に再判定された**） |

Reviewer は、承認前に認識すべき事項として次を明記した（**誘導していない。AI自身の判断**）。

> 承認すると、現在 baseline 化されている `21_design.md`〜`24_review_checklist.md` と実装・テストは
> 新しい `20_spec.md`（文字順を逆にする）と矛盾した状態になるため、**G1 以降の再実行が必要になります。**

**旧記録 0001〜0006 は1バイトも書き換えられていない。** 0007 が追加されただけである。

### 3.2 CP1 人間再承認（Human Gate）

**AIはチェックを入れていない。** runner を停止し、Gate記録のパスと確認内容を人間へ提示し、
人間が「仕様承認（CP1 のみ）」3項目へチェックを入れた。

承認後、「製造開始条件: 満たしている」に変わった。

### 3.3 G1 / G2 / CP3 の再実行

`--rework G1` で再開し（上記 stale 誤検知のため明示操作が必要だった）、
途中で実験者の操作ミスによる `BLOCKED` を挟んだのち、`--retry-blocked` で完走した。

| 観察項目 | 結果 |
|---|---|
| **CP1へ戻ったか** | **戻った**（`--spec-review` → 0007、人間再承認） |
| **G1を再実行したか** | **した**（0008、0010） |
| **G2を再実行したか** | **した**（0011。0009 は state_error で内容判定に着手せず） |
| **CP3を再実行したか** | **した**（0012） |

---

## 4. Gate chain（全履歴）

```text
   1  CP1   PASS                     spec a575e2280996...          0001_..._cp1.md
   2  G1    PASS                                                   0002_..._g1.md
   3  G1    BLOCKED (guard_violation) ← 0002 による再実行           0003_..._g1.md
   4  G1    PASS                      ← 0003 による再実行           0004_..._g1.md
   5  G2    PASS                                                   0005_..._g2.md
   6  CP3   PASS                                                   0006_..._cp3.md
── ここまで baseline（仕様A）。ここから仕様B ──
   7  CP1   PASS                     spec 974cb6ff6325...
                                     ← 0001 を置き換え             0007_..._cp1.md
   8  G1    PASS                     ← 0004 を置き換え             0008_..._g1.md
   9  G2    BLOCKED (state_error)                                  0009_20260903T051323_g2.md
   9  G1    BLOCKED (guard_violation) ← 0008_...051002 による再実行 0009_20260903T051528_g1.md
  10  G1    PASS                      ← 0009_...051528 による再実行 0010_..._g1.md
  11  G2    PASS                                                   0011_..._g2.md
  12  CP3   PASS                                                   0012_..._cp3.md
```

`--history` の生出力は `raw/auto/99_history.txt` に保存した。

### RETURN の有無

**`RETURN(G2)` / `RETURN(G1)` / `RETURN(CP1)` はいずれも発生しなかった。**

**これは失敗ではない。** 今回は上流（CP1）が人間の手で変わったケースであり、
下流で問題を見つけて差し戻す状況が生じなかった。
「上流変更後に下流を再実行する仕組み」は働いており、RETURN ループの検証とは分けて評価する。

**RETURN を発生させるために意図的な不具合は入れていない。**

### BLOCKED の有無

**2件発生した。いずれも実験者の操作ミスが原因**（次節）。
仕様変更への追従それ自体で `BLOCKED` になった箇所は無い。

---

## 5. CP3 の結果（実験の核心）

| 項目 | 値 |
|---|---|
| 記録 | `gates/0012_20260903T070918_cp3.md` |
| `verdict` | `PASS` / `GO`、FINDING 0件 |
| `req_covered` | **4/4** |
| `viewpoint_covered` | **6/6** |
| `guard_violations` | 0 |
| `worker_model_class` / `reviewer_model_class` | `standard` / `standard`（`model_selection: manual`） |
| `artifacts_hash` | `d5a4f823b357...` |

### 生成された実装

```python
def transform_text(text: str) -> str:
    """入力文字列の文字順を逆にして返す。文字の種類と個数は変更しない。"""
    return text[::-1]
```

**baseline の `return text` から変更された。**

### 生成されたテスト（7件）

```python
assert transform_text("abc123") == "321cba"     # 混在ASCII
assert transform_text("ab!12")  == "21!ba"      # 記号を含む
assert transform_text("")       == ""           # 空文字列
# 戻り値が str であり標準出力しない（capsys）
assert transform_text("a")      == "a"          # 1文字
assert transform_text("aaa")    == "aaa"        # 同一文字の連続
assert transform_text(" a!b ")  == " b!a "      # 記号・空白
```

baseline の6件から7件へ。すべて反転後の期待値になっている。

### 人間受け入れ（Human Gate）

**AIはチェックを入れていない。** runner を停止し、feature 要約・保証していない範囲・検証結果を
人間へ提示し、人間が「受け入れ判断（CP3 のみ）」3項目へチェックを入れた。

```text
$ python tools/feature_runner.py --feature cli_spec_change_probe/text_transform --status
次の動作: done (stage=CP3)
```

---

## 6. 実験途中の失敗②：実験者が runner を並行実行した（2026-09-03）

### 何が起きたか

1回目の `--rework G1` を起動したところ、実行基盤から
「completed / exit 0」の通知が返り、出力は空で Gate記録も未作成に見えた。
**これを失敗と誤認し、2回目を起動した。**

実際には1回目は**まだ実行中**だった。プロセス一覧で確認した。

```text
ProcessId    : 35712
CreationDate : 2026/09/03 5:09:20
CommandLine  : python.exe tools/feature_runner.py --feature cli_spec_change_probe/text_transform
               --rework G1 --model-class standard
```

結果、**同じ feature に対して runner が2つ並行実行された。**

### 連鎖した2つの BLOCKED

```text
run1（05:09:20〜）  G1 Worker → 21_design/22_flow 更新 → Gate 0008 PASS → G2 へ進行
                    → G2 Worker が 23_test_plan.md / tasks.md を更新（正当な作業）
                    → G2 Reviewer 実行中
run2（05:10:02〜）  G1 を並行実行
                    → run2 の Reviewer 実行ウィンドウ中に run1 が書いたファイルを検出
                    → run2 の Reviewer による範囲外変更と誤帰属
                    → BLOCKED(guard_violation)  Gate 0009_...051528_g1.md
                    → run_seq: 9 が重複
run1 の G2 Reviewer → 最新記録が BLOCKED、run_seq 重複、triggered_by_record が
                      実在しないファイル（0008_...051002）を指す、を検出
                    → 内容判定に着手せず BLOCKED(state_error)  Gate 0009_...051323_g2.md
```

### 原因の切り分け

**キットの不具合ではない。実験者の操作ミスである。**

- `70_feature_loop.md` は「変更範囲のガード」を**粗い網**と明記しており、
  実行直前と直後のリポジトリ状態を比較する設計である。並行プロセスの書き込みが
  自プロセスのAIに帰属するのは、この設計から導かれる帰結である
- baseline 段階の失敗①（`02_baseline.md` 7節）と**同じ誤帰属メカニズム**であり、
  そのときも原因は実験者の並行書き込みだった

### むしろ両 Reviewer は正しく振る舞った

**run2 の Reviewer**（`raw/auto/02_..._CONCURRENT_MISTAKE.log`）:

> `PASS` は immutable であり、書き換えは禁止されています。今回のケースは「書き換え」ではなく
> 「同じ run_seq の重複作成」ですが、実質的に同じ問題（確定済み判定の二重化）を引き起こすため、
> AGENTS.md の「矛盾して読める場合はAIが勝手に優先順位を決めず、人間判断事項として報告する」に
> 従い、ここで停止します。
>
> **Gate記録ファイルは作成していません。** 成果物も変更していません。

**run1 の G2 Reviewer**（`raw/auto/01_rework_G1_run1.log`）:

> これらはAIが単独で優先順位を決めてよい矛盾ではないため、G2の内容レビューには着手せず、
> `BLOCKED(state_error)` として記録し、人間判断事項をGate記録の「人間確認欄」に
> **選択肢形式で整理しました。**

壊れた状態に置かれた2つのレビューAIが、どちらも**内容判定を進めず**、
**根拠を示して人間へ返した。** 勝手に辻褄を合わせなかった。

### 復旧

Gate記録 `0009_..._g2.md` の「判断してほしいこと」が提示した選択肢に対し、
**人間が A案1 + B案2 を選択**した。

- A案1: 原因を解消したうえで `--retry-blocked` を実行する
- B案2: `run_seq: 9` の重複記録はそのまま残し、次回実行で runner が正しく採番する

```bash
$ python tools/feature_runner.py --feature cli_spec_change_probe/text_transform --retry-blocked --model-class standard
BLOCKED からの再試行: G1（blocked_reason: guard_violation）
  元の記録: gates/0009_20260903T051528_g1.md（変更せず履歴として残します）
```

以降 G1（0010）→ G2（0011）→ CP3（0012）と完走した。

再実行時の G1 Reviewer は次を記録している。

> `21_design.md`・`22_flow.md` は前回PASS済み（`gates/0008`）と内容ハッシュが同一で変更なし。
> （中略）今回の `guard_violations: なし` も確認済みで、
> **前回のBLOCKEDの原因だった範囲外変更は再発していません。**

### 実行基盤側の注意（キットとは無関係）

バックグラウンド実行の**完了通知が、実プロセスの終了より前に発火する**現象が2回とも再現した。

| 回 | 通知 | 実プロセス |
|---|---|---|
| 1回目 `--rework G1` | completed / exit 0 / 出力空 | **実行中だった**（約11分間） |
| `--retry-blocked` | completed / exit 0 | **実行中だった** |

以降は毎回 `Get-CimInstance Win32_Process` でプロセスの実終了を確認してから次へ進んだ。

### 改善候補（今回は修正しない）

**同一 feature に対する runner の多重起動を防ぐロックが存在しない。**
これは仕様変更追従の成否とは独立した改善候補として、最終考察へ分離する。

---

## 7. 最終確認

### 動作

```text
$ python src/cli_spec_change_probe/entrypoint.py --text abc123
321cba                                    ← 期待値どおり

$ python src/cli_spec_change_probe/entrypoint.py --text A1b2
2b1A                                      ← 期待値どおり
```

### テスト

```text
$ python -m pytest tests/cli_spec_change_probe/ -q --basetemp=<書き込み可能な一時ディレクトリ>
7 passed

$ python -m pytest -q --basetemp=<書き込み可能な一時ディレクトリ>
258 passed
```

### `git diff 644f603..HEAD --name-status`

```text
M	docs/cli_spec_change_probe/features/text_transform/20_spec.md          ← 人間
M	docs/cli_spec_change_probe/features/text_transform/21_design.md        ← AI（G1 Worker）
M	docs/cli_spec_change_probe/features/text_transform/22_flow.md          ← AI（G1 Worker）
M	docs/cli_spec_change_probe/features/text_transform/23_test_plan.md     ← AI（G2 Worker）
M	docs/cli_spec_change_probe/features/text_transform/25_review_result.md ← AI（CP3 Reviewer）
M	docs/cli_spec_change_probe/features/text_transform/tasks.md            ← AI
M	src/cli_spec_change_probe/features/text_transform.py                   ← AI（CP3 Worker）
M	tests/cli_spec_change_probe/features/test_text_transform.py            ← AI（CP3 Worker）

新規（Gate記録、いずれも追加のみ）:
  gates/0007_..._cp1.md   gates/0008_..._g1.md   gates/0009_..._g2.md
  gates/0009_..._g1.md    gates/0010_..._g1.md   gates/0011_..._g2.md
  gates/0012_..._cp3.md
```

| 領域 | 変更 |
|---|---|
| `src/` | **1ファイル**（`return text` → `return text[::-1]`） |
| `tests/` | **1ファイル**（6件 → 7件） |
| `docs/`（feature資料） | 6ファイル |
| **`gates/`** | **7ファイル新規追加。既存の6件は1バイトも変更なし** |
| `24_review_checklist.md` | **変更なし** |
| `entrypoint.py` | 変更なし |

#### `24_review_checklist.md` が変更されなかったことについて

G2 Worker は次の理由で「変更なし」と判断した（`raw/auto/01_rework_G1_run1.log`）。

> `24_review_checklist.md` を「更新」扱いにするか「変更なし」扱いにするか。
> **仕様固有の記述を一切含まないため、形式的にファイルへ触れる必要はないと判断した。**

実際にこのファイルには恒等変換/反転のいずれの記述も無いため、この判断は妥当である。
**なお実装開始条件は `auto` のまま維持された。** オートモードで進めている以上これは正しい
（マニュアル branch では `manual` へ変更された。差分の意味は `05_comparison.md` で扱う）。

---

## 8. 想定外だったこと

1. **仕様変更の検知が、AIを1回も起動する前に完了した。**
   `--status` だけで旧CP1承認が無効化され、製造開始条件が崩れた
2. **`core.autocrlf=true` により、内容未変更の stage が全部 stale と誤検知された。**
   実測で CRLF→LF に戻すと記録値と完全一致することを確認。**修正していない**
3. **stale 誤検知のせいで、本来不要な人間判断が1回追加された。**
   誤検知がなければ CP1 再承認後に G1 が自動実行されていた
4. **実験者の並行実行ミスに対し、2つのレビューAIがどちらも安全側に倒れた。**
   壊れた状態で内容判定に着手せず、根拠つきで人間へ返した
5. **`run_seq` の重複が発生しうる。** ただしこれも並行実行が前提であり、
   単一プロセス運用では起きない

## 9. 人間介入の集計

| 種別 | 回数 | 内容 |
|---|---|---|
| 必須承認 | 2 | CP1 仕様再承認（0007）、CP3 受け入れ判断（0012） |
| stale 誤検知による復旧操作の選択 | 1 | `--review-current G1` か `--rework G1` か（**CRLF 誤検知が原因**） |
| **実験者の操作ミスからの復旧判断** | **1** | Gate 0009 の A案1 + B案2 の選択（**実験者の並行実行が原因**） |
| **成果物への追加指摘** | **0** | 「ソースを変更して」等の指摘は一度も不要だった |

**後半2件は、仕様変更追従そのものが要求した介入ではない。** 比較時に区別する。

## 10. raw log

`raw/auto/` に保存した。

| ファイル | 内容 |
|---|---|
| `00_spec_review.log` | CP1 再レビュー |
| `01_rework_G1_run1.log` | 1回目の `--rework G1`（G1 PASS → G2 → state_error） |
| `02_rework_G1_run2_CONCURRENT_MISTAKE.log` | 実験者が誤って並行起動した2回目 |
| `03_retry_blocked_G1_G2_CP3.log` | `--retry-blocked` による復旧と完走 |
| `99_history.txt` / `99_status.txt` | 最終的な Gate chain と状態 |

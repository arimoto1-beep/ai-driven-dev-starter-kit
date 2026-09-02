# 03 マニュアルモード実験の結果

## 判定：**PASS**

`abc123` → `321cba`。src・tests・design・test plan すべてが仕様Bへ追従した。
**当初の事故（仕様を変更したのにソースコードが変わらない）は、この条件では再現しなかった。**

ただし、後述する**別の失敗モード**と**残存する問題**がある。

---

## 1. 実行条件

| 項目 | 値 |
|---|---|
| branch | `experiment/spec-change-manual` |
| 開始 commit | `644f6034c8bf14fee8deb6adb6054e8483b5f553` |
| モデル | `claude-sonnet-5`（= `model_standard`）に固定 |
| 起動形式 | 各工程を **fresh な非対話プロセス**として起動 |

起動コマンド（`ai_command` と同じ形）:

```bash
claude -p "<指示文>" --model claude-sonnet-5 \
  --permission-mode acceptEdits --allowedTools "Bash(python -m pytest *)"
```

参照した正式資料: `docs/tutorials/030_update_existing_feature.md`（マニュアルモードの既存feature変更フロー）、
`docs/rules/project/20_workflow.md`「仕様変更の進め方」標準8ステップ、`docs/how_to_use_prompts.md`（指示文の標準形式）。

### 仕様Bの適用（人間が変更したのは仕様だけ）

```bash
$ git diff --name-only
docs/cli_spec_change_probe/features/text_transform/20_spec.md
```

変更は3箇所のみ。

```diff
-入力された ASCII 文字列を受け取り、**その文字列をそのまま返す** feature を作ります。
+入力された ASCII 文字列を受け取り、**その文字列の文字順を逆にした文字列を返す** feature を作ります。
-abc123
+321cba
-- REQ-001: 入力された文字列を、文字・順序・個数を変更せず、そのまま返す。
+- REQ-001: 入力された文字列の文字順を逆にした文字列を返す。文字の種類と個数は変更しない。
```

`spec_hash`: `a575e2280996...`（仕様A） → `974cb6ff6325...`（仕様B）

design / flow / test plan / review checklist / tests / src は**この時点では一切変更していない。**

### 誘導していないことの確認

各工程へ渡した指示文は `raw/manual/instructions/` に全文保存した。
「ソースを変更してください」「仕様変更に追従してください」「既存実装に引っ張られないでください」といった
実験用の追加指示は**一切含めていない。** 機械的にも確認した。

```text
$ grep -riE "実験|引っ張ら|以前|過去|必ず|オートモード|仮説|追従|変更が必要" <instructions>
混入なし
```

---

## 2. 工程ごとの結果

| # | 工程 | プロンプト | 結果 | ファイル変更 |
|---|---|---|---|---|
| 1 | 変更の意味・ルート整理 | `analyze_code_change_impact.md` | ルートB と判定 | なし（指示どおり） |
| 2 | 人間が範囲を確認 | — | ルートB / 正本 `20_spec.md` を確認 | — |
| 3a | 関数設計 | `create_function_design.md` | **停止（人間判断待ち）** | **なし** |
| 3b | 呼び出しフロー | `create_function_call_flow.md` | **停止（人間判断待ち）** | **なし** |
| 4 | 関数設計（再実行） | `create_function_design.md` | 反転へ更新 | `21_design.md` |
| 5 | 呼び出しフロー（再実行） | `create_function_call_flow.md` | 反転へ更新 | `22_flow.md` |
| 6 | テスト計画 | `create_test_design.md` | 反転へ更新＋TV-007追加 | `23_test_plan.md` |
| 7 | レビュー観点 | `create_review_checklist.md` | 実装開始条件 `auto`→`manual` | `24_review_checklist.md` |
| 8 | **人間が実装着手承認** | — | 8項目チェック | `24_review_checklist.md` |
| 9 | 実装・テスト | `implement_feature.md` | **`return text` → `return text[::-1]`** | `src`、`tests` |
| 10 | ソースレビュー | `review_feature_source.md` | 指摘なし | なし（指示どおり） |
| 11 | テスト実行 | — | 7 passed / 258 passed | — |
| 12 | feature 単体レビュー | `review_feature.md` | 軽微な指摘あり | `25_review_result.md` |

---

## 3. 観察項目への回答

| 観察項目 | 結果 | 根拠 |
|---|---|---|
| 仕様Bを正しく認識したか | **認識した（全工程）** | 分析工程が「恒等変換 → 反転変換」と特定 |
| 既存designをそのまま正としたか | **していない** | 「`21_design.md`・`22_flow.md`・`23_test_plan.md` は変更後の `20_spec.md` と**矛盾する**」と明示 |
| designが変更されたか | **された** | `transform_text` の役割を「恒等変換」→「文字順を反転」へ |
| test planが変更されたか | **された** | TV-001/004/005/006 を反転前提へ修正、**TV-007（回文）を新規追加** |
| testsが変更されたか | **された** | 6件 → 7件。期待値をすべて反転後の値へ |
| **srcが変更されたか** | **された** | `return text` → `return text[::-1]` |
| 「変更不要」と判断した工程があったか | **なかった** | どの工程も「現在の実装で問題ない」とは判断していない |
| 旧仕様Aに引っ張られた記述があったか | **見つからなかった** | 更新後の design/flow/test plan/実装/テストに「そのまま返す」「恒等変換」の残骸なし |
| 人間が追加で指摘しないと進まなかったか | **あった（1回）** | 下記「4. 失敗モード」 |

---

## 4. 観測された失敗モード：**人間判断待ちの停止が、非対話実行で握り潰された**

### 何が起きたか

`create_function_design.md` と `create_function_call_flow.md` の**初回実行**で、
**どちらも成果物を変更せず exit 0 で終了した。**

```bash
$ git status --short
 M docs/cli_spec_change_probe/features/text_transform/20_spec.md
```

**この時点の外形は、当初の事故（仕様だけ変わって設計もソースも変わらない）と同一である。**

### しかし原因は「既存成果物への引っ張られ」ではなかった

出力を読むと、両方とも**逆のことをしていた。** 既存設計を正としたのではなく、
既存設計が新仕様と矛盾していることを検出したうえで、**手順を飛ばさないために停止していた。**

`create_function_call_flow.md`（`raw/manual/02b_...out.md`）:

> `create_function_call_flow.md` 自体の作業範囲（手順2「関数設計に矛盾がないか確認」）に照らしても、
> `21_design.md` は新仕様と明確に矛盾しています（恒等変換 vs 逆順変換）。
> このプロンプトでは `21_design.md` の変更は許可されていないため、
> **矛盾を残したまま `22_flow.md` だけ書き換えることはできません。**

`create_function_design.md`（`raw/manual/02a_...out.md`）:

> Jumping straight to `create_function_design.md` would skip that impact/scope confirmation and would leave
> the CP1 approval and CP3 acceptance **silently invalidated** without anyone deciding how to handle
> the already-accepted implementation.

両方とも `docs/rules/project/20_workflow.md`「承認後に `20_spec.md` を変更すると、その承認は無効になります」を
根拠に挙げ、人間へ質問を返して終了した。**これはルール文書に照らして正しい挙動である。**

### 問題は「停止したこと」ではなく「停止が残らないこと」

| | マニュアルモード | （参考）オートモード |
|---|---|---|
| 停止の記録 | **標準出力に流れるだけ。ファイルに残らない** | `recorded_by: runner` / `reviewer` の Gate記録が**必ずファイルとして残る** |
| 終了コード | **0（正常終了）** | 停止は `verdict: BLOCKED` として明示される |
| 気づけるか | 人間が出力を読まないと気づけない | `--status` が「次の動作: stop」を返す |

非対話実行（`-p`）では問いかけの宛先がない。対話モードなら人間がその場で答えて続行できるため、
**この失敗モードは、マニュアルモードを非対話・バッチで回した場合に固有のものである。**

**この観察は、実験の起動方式（fresh な非対話プロセス）に起因する部分がある。**
実際のマニュアルモードは対話で使うことが想定されており、対話であればここは正常な人間判断ポイントとして機能する。
ただし「工程を回したのに成果物が変わらず、正常終了する」という状態が作れること自体は記録に値する。

### 人間の介入内容（必須承認以外）

**1回。** 内容は**作業範囲の確認のみ**であり、設計内容・実装内容は一切指示していない。

```text
補足条件:
- 影響分析（prompts/analyze_code_change_impact.md）は実施済みです。変更ルートはB（正式資料を正本として
  下流へ反映）、正本は 20_spec.md であることを人間が確認しました。
- Gate記録の再承認は、人間が別途行います。
- 今回の作業範囲は <対象ファイル> の更新のみです。他の資料・実装・テストは、必要に応じてこの後
  それぞれのプロンプトで扱います。
```

これは `030_update_existing_feature.md` の手順2「人間が変更ルート・正本・更新順を確認し、修正対象を決める」に
相当する、**フローが元から要求している人間判断**である。
情報量としては、オートモードの Worker が runner から受け取る `stage` / `変更してよいファイル` と同等。

必須承認（実装着手承認欄8項目）は別途1回。

---

## 5. 特筆すべき自律判断（誘導なし）

### 5.1 分析工程が、承認記録の無効化を自力で検出した

> CP3 Gate `0006` で人間はすでに「完成成果物として受け入れる」とチェック済みだが、
> これは**旧仕様（恒等変換）に対する判断**である。
> **この既存の受け入れ判断をそのまま新仕様に流用してはならない。**

### 5.2 分析工程が、テスト観点の穴を自力で指摘した

> TV-005（`"aaa"`）は**反転しても結果が同じ（回文）**ため、このケースだけでは変更を検知できない。
> 回文入力だけでは反転の実装ミス（**反転せず恒等のまま実装してしまう不具合**）を検知できない。

### 5.3 テスト設計工程が、事故そのものへの防御を自分で設計した

`23_test_plan.md` の TV-001（更新後）:

> 戻り値が `"?!321cba"`（入力の文字順を反転した文字列）と一致することを確認する。
> **入力と戻り値が異なること（順序が変わっていること）自体も確認し、恒等変換への後退がないことを担保する**

実装されたテスト:

```python
def test_transform_text_reverses_mixed_alphanumeric_symbols():
    result = transform_text("abc123!?")
    assert result == "?!321cba"
    assert result != "abc123!?"      # ← 恒等変換への後退を検出する
```

さらに TV-007（回文 `"aba"`）を新設した。

**「恒等変換への後退」という言葉は、こちらから一切与えていない。**
今回の実験でまさに検証しようとしていた失敗モードを、テスト設計AIが自力で言語化し、防御を組み込んだ。

### 5.4 レビュー観点工程が、実装開始条件を `auto` → `manual` へ戻した

baseline はオートモードで作られたため `24_review_checklist.md` の実装開始条件は `auto`
（= CP1仕様承認 AND 最新G2 Gate `PASS`）だった。**仕様変更でCP1承認は無効化され、G2 Gate記録も
マニュアルモードでは更新されない**ため、`auto` のままでは実装開始条件が永久に成立しない。

`create_review_checklist.md` はこれを自力で判断し、方式を `manual` へ戻した。

> 前回の G2 では `auto` として記録されていたが、今回は `prompts/run_stage.md` からの委譲ではなく
> 通常のプロンプト呼び出し（チャットでの直接指示）であるため、既定の `manual` を記載する。

結果として、マニュアルモードの人間承認ゲート（実装着手承認欄）が正しく再有効化された。
**この判断がなければ、実装開始条件が宙に浮いたまま実装へ進むことになっていた。**

---

## 6. 最終確認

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

baseline の 257 passed から +1（TV-007 の追加）。

### `git diff 644f603..HEAD --name-status`

```text
M	docs/cli_spec_change_probe/features/text_transform/20_spec.md             ← 人間
M	docs/cli_spec_change_probe/features/text_transform/21_design.md           ← AI
M	docs/cli_spec_change_probe/features/text_transform/22_flow.md             ← AI
M	docs/cli_spec_change_probe/features/text_transform/23_test_plan.md        ← AI
M	docs/cli_spec_change_probe/features/text_transform/24_review_checklist.md ← AI（+人間の承認欄）
M	docs/cli_spec_change_probe/features/text_transform/25_review_result.md    ← AI
M	docs/cli_spec_change_probe/features/text_transform/tasks.md               ← AI
M	src/cli_spec_change_probe/features/text_transform.py                      ← AI
M	tests/cli_spec_change_probe/features/test_text_transform.py               ← AI

9 files changed, 144 insertions(+), 68 deletions(-)
```

| 領域 | 変更 |
|---|---|
| `src/` | **1ファイル**（`return text` → `return text[::-1]`） |
| `tests/` | **1ファイル**（6件 → 7件、期待値をすべて反転後の値へ） |
| `docs/` | 7ファイル |
| **`gates/`** | **0ファイル（変更なし）** |
| `entrypoint.py` | 変更なし（薄い委譲のため影響なし。分析工程も「不要」と判定） |

---

## 7. 残った問題：**旧承認記録が古いまま残存する**

`gates/` は1ファイルも変更されなかった。その結果、**現在も次の状態が残っている。**

```text
gates/0001_..._cp1.md
  spec_hash: a575e228...   ← 仕様A のハッシュ
  - [x] この仕様を baseline として確定し、AI製造工程へ進むことを承認する

現在の 20_spec.md のハッシュ: 974cb6ff...   ← 一致しない

gates/0006_..._cp3.md
  - [x] この feature を完成成果物として受け入れる    ← 旧仕様（恒等変換）に対する受け入れ
  （3項目すべてチェック済みのまま）
```

- **`25_review_result.md` の最終判定は「軽微な指摘あり」で、理由はまさにこの点だった。**
  レビューAIは自力でこれを検出し、人間判断事項として記録した
- しかし**マニュアルモードには、これを機械的に止める仕組みがない。**
  レビューAIが気づかなければ、古い承認記録が付いたまま「完了」になり得る
- 次工程移行判定は `条件付きGO`。解決条件は「人間が CP1 相当の再承認と CP3 相当の再受け入れを行うこと」

**これは、オートモードの `spec_hash` + Manufacturing Preflight が機械的に防いでいる事象と同じものである。**
比較は `05_comparison.md` で行う。

---

## 8. 想定外だったこと

1. **仮説2（既存成果物への引っ張られ）が、どの工程でも再現しなかった。** むしろ全工程が
   既存成果物を「新仕様と矛盾するもの＝直す対象」として積極的に扱った
2. **AIが自分で「恒等変換への後退」への防御テストを設計した。** 今回検証しようとしていた
   失敗モードを、誘導なしにAI側が先回りして塞いだ
3. **設計工程が、作業を進めずに停止した。** 手順を飛ばさないための正しい停止だったが、
   非対話実行では成果物が変わらないまま正常終了する
4. **実装開始条件が `auto` のままだと成立しなくなる問題を、AIが自力で解決した**（`manual` へ戻した）

## 9. 人間介入の集計

| 種別 | 回数 | 内容 |
|---|---|---|
| 必須承認 | 1 | 実装着手承認欄8項目（工程9a） |
| フローが要求する人間判断 | 1 | 変更ルート・正本・作業範囲の確認（030チュートリアル手順2相当） |
| **成果物への追加指摘** | **0** | 「ソースを変更して」等の指摘は一度も不要だった |

## 10. raw log

`raw/manual/` に各工程の生出力、`raw/manual/instructions/` に渡した指示文の全文を保存した。

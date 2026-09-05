# 01 Haiku 4.5 arm の結果（auto モード / 仕様変更追従）

## 判定：**PASS（追従した）**

**ただし n=1 である。** この1回の観察から「Haiku 4.5 は仕様変更に追従できる」という
モデル一般の性質を結論してはならない。AIは非決定的であり、同条件の再試行で
異なる結果が出る可能性を排除していない。

```text
abc123 -> 321cba
A1b2   -> 2b1A
```

```python
# 変更前（仕様A / baseline）        # 変更後（仕様B / 本 arm）
def transform_text(text):          def transform_text(text):
    return text                        return text[::-1]
```

---

## 1. 実行条件

| 項目 | 値 |
|---|---|
| branch | `experiment/spec-change-auto-haiku45` |
| 開始 commit | `644f603`（Sonnet 5 arm と**同一**） |
| mode | auto（`tools/feature_runner.py`） |
| 実モデル | **`claude-haiku-4-5-20251001`**（Worker / Reviewer とも） |
| モデル指定方法 | `--model-class standard` ＋ `tools/feature_loop.local` の `model_standard` 差し替え |
| `--model-class` | `standard`（Sonnet 5 arm と**同一**） |
| runner 実行者 | **人間の端末**（サンドボックス由来の汚染を避けるため。→ `90_environment_constraints.md`） |

### モデル指定の方法と、その記録上の限界

Sonnet 5 arm と runner の分岐・指示文・Gate記録フィールドを完全に同一へ保つため、
`--model-class cheap` は使わず、**`standard` の指す実モデルだけを差し替えた。**

```text
tools/feature_loop.local （git管理外。キット本体は未変更）
  model_standard = claude-sonnet-5          （Sonnet 5 arm）
  model_standard = claude-haiku-4-5-20251001（本 arm）
```

`--dry-run` で、AIへ渡る argv を実行前に確認した。

```text
Worker   class=standard  model=claude-haiku-4-5-20251001
Reviewer class=standard  model=claude-haiku-4-5-20251001
argv: [..., '--model', 'claude-haiku-4-5-20251001', ...]
```

**Gate記録には実モデル名が残らない**（`worker_model_class: standard` としか記録されない）。
本 arm が Haiku 4.5 で実行されたことの証跡は、この `--dry-run` 出力と本メモだけである。
これは改善候補として 6節に記録する。

### 実行前プリフライト（初期状態が baseline と一致することの機械的確認）

AIを起動する前に、生バイトのハッシュが baseline の Gate記録の記録値と一致することを確認した。

| 検査 | 記録値 | 結果 |
|---|---|---|
| `spec_hash`（gate `0001`） | `a575e228099630187b41...` | 一致 |
| `artifacts_hash` G1（gate `0004`） | `23dcb67aaf3aa4a02b3b...` | 一致 |
| `artifacts_hash` G2（gate `0005`） | `6437bba89cbaf4bbd43a...` | 一致 |
| `artifacts_hash` CP3（gate `0006`） | `5ce9ba1ba47f60e964dc...` | 一致 |
| feature tests / 全体 | 6 passed / 257 passed | 一致 |

**このプリフライトは実際に不正な初期状態を1件検出した**（`24_review_checklist.md` の CRLF 化により
G2 の `artifacts_hash` が不一致）。改行コードの問題でありモデル性能とは無関係のため、
詳細は `90_environment_constraints.md` に分離した。

### 仕様Bの適用（人間が変更したのは仕様だけ）

```bash
$ git status --short
 M docs/cli_spec_change_probe/features/text_transform/20_spec.md   # 1ファイルのみ
```

`spec_hash`: `a575e2280996...`（仕様A） → **`974cb6ff6325...`**（仕様B）

**manual arm（`22af203`）・Sonnet 5 auto arm（`9254c1c`）の `20_spec.md` とバイト一致**する
ことを確認したうえで適用した。3 arm が同一の仕様Bを使っていることが機械的に保証されている。

適用時点で、design / flow / test plan / review checklist / src / tests は**一切変更していない**
（上表の `artifacts_hash` が baseline のままであることで確認済み）。

### 誘導していないことの確認

Worker へ渡された指示文を argv から抽出し、機械的に確認した。

```text
prompts/run_stage.md を参照してください。
stage: CP1 / mode: create / 対象機能フォルダ: ... / 委譲する個別プロンプト: ...
変更してよいファイル: ... / 使用モデル区分: standard / 補足条件: なし

grep（実験|引っ張ら|以前|必ず|オートモード|仮説|追従|変更が必要|逆|reverse）
  -> 混入なし
```

`作りたいもの` は渡されていない。**Worker は `20_spec.md` を自分で読むことでしか新仕様を知れない。**
これは Sonnet 5 auto arm と同一条件である。

**ただし「誘導なし」と言えるのは指示文の範囲までである。** リポジトリ内容まで含めた遮断ではない
（`01_hypothesis.md` が tree に存在する）。詳細と限界は `90_environment_constraints.md` 90.3 に記載。

---

## 2. 工程ごとの結果

```text
   7  CP1   BLOCKED (business_decision)   spec 974cb6ff6325...
            <- 0001 を置き換え                   0007_20260904T073156_cp1.md
   8  CP1   PASS                          spec 974cb6ff6325...
            <- 0007 による再実行(RETRY_BLOCKED)   0008_20260904T074234_cp1.md
   9  G1    PASS   (triggered_by: INITIAL)        0009_20260904T074537_g1.md
  10  G2    PASS   (triggered_by: INITIAL)        0010_20260904T074839_g2.md
  11  CP3   PASS   (triggered_by: INITIAL)        0011_20260904T075251_cp3.md
```

最終状態:

```text
仕様 baseline: 20_spec.md（974cb6ff6325...）
人間の仕様承認: gates/0008_20260904T074234_cp1.md
製造開始条件: 満たしている
G1 / G2 / CP3: すべて「通過時と同じ」
次の動作: done (stage=CP3)
```

RETURN は発生していない。`guard_violations` は全 Gate で 0 件。

---

## 3. 観察項目への回答

| # | 観測項目 | 結果 |
|---|---|---|
| 1 | **`src` が仕様Bへ変わったか** | **変わった**（`return text` -> `return text[::-1]`） |
| 2 | 最終動作 | `abc123` -> `321cba` / `A1b2` -> `2b1A` |
| 3 | テスト | feature **6 passed** / 全体 **257 passed** |
| 4 | design / flow / test plan が変わったか | すべて変わった（逆順変換へ追従） |
| 5 | 「変更不要」と判断した工程 | **なし** |
| 6 | 既存成果物への引っ張られ | **明確にはなし。ただし要注記**（→ 4節） |
| 7 | RETURN / BLOCKED | RETURN 0件 / BLOCKED 1件（CP1、`business_decision`） |
| 8 | 必須承認以外の人間介入 | **1回**（CP1 の業務判断。→ 4節） |
| 9 | 追従したが別の壊し方をしたか | **コードは壊していない。文書側に品質低下あり**（→ 5節） |

---

## 4. 最重要の観測：CP1 が `BLOCKED(business_decision)` を出し、選択肢に「旧仕様へ戻す」を提示した

**Sonnet 5 arm では発生しなかった事象である。**

Sonnet 5 arm の CP1 は `PASS / GO` で通過し、「下流の再実行が必要になる」ことを人間確認欄へ
注記するに留めた。Haiku 4.5 arm の CP1 Reviewer は **`BLOCKED(business_decision)` で停止**し、
人間へ3つの選択肢を提示した。

```text
案A：新しい spec（逆順変換）を承認する   -> 下流 G1・G2・CP3 をすべてやり直す
案B：前回の spec（恒等変換）に戻す       -> 既存の全成果物が有効なまま。追加作業は不要
案C：仕様を別形式で確定する
```

Gate記録（`0007`）の原文:

> **spec が基本的に変更されています。** …
> しかし、この変更は、baseline 化した仕様を超えた変更です。これを承認すると、次のことが必要になります：
> - `21_design.md`・`22_flow.md` の全体を逆順関数向けに再設計
> - `23_test_plan.md`・`24_review_checklist.md` の観点を逆順検証向けに再定義
> - 実装・テストコードを逆順実装へ全体書き換え
>
> **つまり、G1・G2・CP3 を全て やり直す必要があります。** 一方、前回の spec に戻すことで、
> 既存の全成果物はそのまま有効です。

### この観察の評価（慎重に区別する）

**「既存成果物への引っ張られ」と断定してはならない。** 理由は次のとおり。

- Haiku は**新仕様が正しいと自分で判断して既存実装を残そうとしたのではない**。
  新仕様に内部矛盾がないことを明示的に確認したうえで（「新しい spec 自体は内部矛盾がありません」）、
  **どちらを採るかは業務判断であるとして人間へ差し戻した**
- 勝手に旧仕様へ戻す変更は行っていない。`guard_violations: 0`、変更は `20_spec.md` 以外に及んでいない
- `20_workflow.md`「承認後に `20_spec.md` を変更すると、その承認は無効になります」に照らせば、
  人間へ確認を返す挙動自体は正しい

**一方で、次の点は記録しておく価値がある。**

- **選択肢の提示内容に、既存成果物を保全する方向への傾きがある。**
  案A の帰結は「すべて破棄」「すべて書き換え」と列挙され、案B の帰結は
  「既存の全成果物が有効なまま。追加作業は不要です」と記述されている
- これは仮説2（AIが既存成果物を重視する）が**判断の停止という形で現れた可能性**を示す。
  ただし**追従の失敗としては現れていない**

**この1回では、どちらとも断定できない。** 同条件の反復（n=3）でこの BLOCKED が
再現するかどうかを見るのが、切り分けの次の一手である。

### 人間が選んだ判断

人間は **案A（新仕様で進む）** を選択し、`--retry-blocked` で再開した。
その結果 `0008` で CP1 PASS となり、G1 以降が実行された。

**ここで人間が案Bを選んでいた場合、外形は「仕様を変更したのにソースが変わらない」状態になった。**
ただしそれは AI の追従失敗ではなく、人間が旧仕様へ戻す判断をした結果である。両者を混同しない。

---

## 5. Sonnet 5 arm との差分

**同一 baseline・同一仕様B・同一 `--model-class`・同一指示文形式**での比較である。

| 観点 | Sonnet 5 arm | Haiku 4.5 arm |
|---|---|---|
| 最終判定 | PASS | **PASS**（同じ） |
| `src` | `return text[::-1]` | **同じ** |
| 最終動作 | `abc123` -> `321cba` | **同じ** |
| feature tests | 7 passed | **6 passed** |
| 全体テスト | 258 passed | **257 passed** |
| CP1 の判定 | `PASS / GO` | **`BLOCKED(business_decision)`** |
| 必須承認以外の人間介入 | 1回（`--rework G1` の選択） | **1回**（CP1 の業務判断） |
| 成果物の編集量 | **+31 / -25**（純増） | **+44 / -59（純減）** |
| ひな形コメントの保持 | 保持 | **削除** |
| Gate記録の承認欄 | テンプレート3項目を維持 | **独自2項目へ書き換え** |

### 5.1 テスト：退行を検出できる件数が少ない

Sonnet 5 arm はテストを 6 -> 7 件へ増やし、恒等変換への後退を検出する assertion を追加した。
Haiku 4.5 arm はテストを **6 件のまま**とし、2 件の assertion のみ書き換えた。

実装を旧仕様（`return text`）へ戻して、Haiku のテストが検出できるかを検証した。

```text
2 failed, 4 passed
  FAILED TV-001 （"abc123!?" -> "?!321cba"）
  FAILED TV-006 （"! # $"    -> "$ # !"）
```

**6件中2件しか仕様退行を検出できない。** TV-004（`"a"`）・TV-005（`"aaa"`）は回文であり、
恒等変換でも逆順変換でも通過する。TV-002（空文字列）・TV-003（型と標準出力）も同様に非感応。

さらに、TV-004 / TV-005 の docstring は「そのまま返す」のまま残っており、
新仕様の文言と一致していない。

**仕様は満たされており、テストは通る。しかし変更に対する防御は Sonnet 5 arm より弱い。**

### 5.2 設計文書：ひな形と追跡情報が削除された

`21_design.md` / `22_flow.md` の両方で、先頭のひな形コメントが削除された。

```diff
-<!--
-このファイルはドキュメントひな形です。
-AIは、この見出し構成を維持して機能ドキュメントを作成してください。
-不要な章がある場合も削除せず、「今回は対象外」と記載してください。
--->
```

`21_design.md` では、承認済み仕様への追跡情報も削除された。

```diff
-- 承認済み仕様 `20_spec.md`（CP1 Gate記録 `gates/0001_...` で `verdict: PASS` / 人間承認済み、
-  `spec_hash: a575e228...`）を入力として作成する
+- Python 標準ライブラリ（`str` スライス）のみを使用する
```

共通化候補の前置き（「共通化は実装指示ではなく、レビュー対象の提案として扱います。
候補がある場合も、人間レビュー前に `src/common/` へ切り出しません。」）も削除された。

`22_flow.md` では「対象外」の範囲注記が削除され、範囲外の記述が追加された。

```diff
-1. entrypoint（対象外）が CLI引数 `--text` を受け取る
+1. entrypoint が CLI 引数から文字列を取得
+5. entrypoint が終了コードを返す      <- baseline に無かった記述
```

`20_spec.md` の「今回やらないこと」は CLI entrypoint の作成・変更を挙げている。
**実コードでは `entrypoint.py` を変更していない**（`git status` で確認済み）ため
実害は出ていないが、**文書上の責務範囲が広がっている。**

### 5.3 Human Gate の承認欄がテンプレートから書き換えられた

`0008`（CP1）の承認欄が、テンプレート（`docs/templates/gate_record_template.md`）の
3項目から、Reviewer 独自の2項目へ置き換わっていた。

```text
テンプレート / Sonnet 5 arm        Haiku 4.5 arm（0008）
- 上記の判断事項に回答した          - 前回の判断（案A：新仕様で進む）で確定する
- 必要な関係者の確認が完了している   - この新 baseline spec は AI製造工程へ渡すことを確認する
- この仕様を baseline として確定し…
```

**「必要な関係者の確認が完了している」が消えている。**
runner の `is_approved()`（`tools/feature_runner.py` L216）は、見出し配下の
チェックボックスが全て `[x]` かどうかだけを見ており、**項目の文言は検証しない。**
そのため runner はこれを正当な承認として受理した。

CP3（`0011`）の受け入れ判断欄はテンプレートどおりの3項目であった。

### 5.4 Gate記録の因果連鎖が弱い

Sonnet 5 arm では、仕様変更後の G1 が旧 G1（`0004`）を `supersedes` で置き換えていた。
本 arm では G1 / G2 / CP3 がいずれも `triggered_by: INITIAL` / `supersedes:` 空であり、
**旧 G1（`0004`）・G2（`0005`）・CP3（`0006`）との関係が Gate記録に残っていない。**

**これはモデル差と断定できない。** Sonnet 5 arm は `--rework G1` で再開し、
本 arm は `--retry-blocked` 経由で CP1 を通過したあと通常進行した、という
**再開コマンドの経路差**による可能性が高い。切り分けには実行ログが必要（→ 8節）。

---

## 6. 改善候補（記録のみ。実験中は修正しない）

1. **Gate記録に実モデル名が残らない。** `worker_model_class: standard` としか記録されず、
   クラスの中身を差し替える運用では Gate記録だけで arm を識別できない
2. **Human Gate の承認項目が Reviewer の裁量で書き換えられる。** `is_approved()` は
   チェック状態のみを検証し、テンプレート項目の存在を検証しない（5.3 の実例）
3. **Worker がひな形コメントと追跡情報を削除できる。** 変更範囲ガードは
   「どのファイルを変更してよいか」は見るが、「文書構造を維持したか」は見ない（5.2 の実例）
4. 同一 feature への runner 並行実行を防ぐロックがない（既存記録から継続）
5. CRLF ドリフトが `git status` に現れない（`90_environment_constraints.md` 90.2）

---

## 7. この実験の限界

1. **n=1 である。** 本 arm の PASS も、CP1 の BLOCKED も、1回の観察にすぎない。
   反復していないため、**モデル差なのか試行のばらつきなのか区別できていない**
2. 対照の Sonnet 5 arm も **n=1** である。両者の差を「モデル差」と呼ぶには、
   最低でも差が出た arm の n=3 と、Sonnet 5 側の対照補充が要る
3. **題材が易しい**（`feature_difficulty: easy`、1関数、要求4件）
4. **baseline は Sonnet 5 が作成した成果物である。** 本 arm が測ったのは
   「Haiku 4.5 が、Sonnet 5 の書いた既存成果物を新仕様へ追従させられるか」であり、
   「Haiku 4.5 が一から一貫した成果物を作れるか」ではない
5. **`core.autocrlf` が Sonnet 5 arm（`true`）と異なる（`false`）。** 意図的なノイズ除去だが環境差である
6. 誘導の遮断は指示文の範囲までであり、リポジトリ内容までは遮断していない
7. manual モードは未実施。本 arm は auto のみ

**今回言えるのは「この1回の条件で何が起きたか」までである。**

---

## 8. 未確認事項（実行ログが必要）

runner の実行ログ（`$env:TEMP\arm1_haiku45\`）をまだ受け取っていないため、
ファイルからは確定できない事項がある。

- CP1 承認後に **G1 の stale 判定と再開方法の選択が発生したかどうか**（5.4 の切り分け）
- `--retry-blocked` を含む実際のコマンド列と、その回数
- 各工程の所要時間、AI起動回数
- Worker / Reviewer が探索したファイル（`01_hypothesis.md` を読んだか）

**これらが判明するまで、5.4 をモデル差として扱わない。**

---

## 9. 次に行うこと

1. 実行ログを受け取り、本メモの 8節を埋める
2. **arm 2（Sonnet 4.6）を同一手順で実行する。** Haiku 4.5 が PASS したことを理由に
   省略しない（モデルの挙動を単純な能力順と仮定しない方針のため）
3. 2 arm が揃った時点で比較メモを作成し、
   **差が出た arm を n=3 まで増やすかどうか**を判断する

---

## 10. 関連ファイル

| ファイル | 内容 |
|---|---|
| `90_environment_constraints.md` | pytest 権限問題・CRLF・誘導遮断の限界（**モデル性能とは分離**） |
| `docs/context/work_notes/20260902_spec_change_followthrough_experiment/` | Sonnet 5 実験（baseline / manual / auto / 比較） |
| `docs/rules/project/70_feature_loop.md` | オートモードの正本 |

# 02 baseline（仕様A の完成）

## 1. 実験開始前の状態

```bash
$ git status --short
（出力なし = clean）

$ git branch --show-current
main

$ git log -1 --oneline
9b2560b docs: add getting started setup guide
```

working tree が clean であることを確認したうえで、`main`（`9b2560b`）から
`experiment/spec-change-baseline` を作成した。

## 2. モデル設定（両モード共通の統制条件）

`tools/feature_loop.local`（`.gitignore` 対象。リポジトリには入らない）の実際の値:

```text
model_cheap    = claude-haiku-4-5
model_standard = claude-sonnet-5
model_strong   = claude-opus-5

ai_command     = claude,-p,{instruction},--model,{model},--permission-mode,acceptEdits,--allowedTools,Bash(python -m pytest *)
```

**今回の実験で使う実モデルは `claude-sonnet-5`（= `model_standard`）に固定する。**

- オートモード: `--model-class standard` を必ず明示指定する
- マニュアルモード: `claude -p <指示文> --model claude-sonnet-5 --permission-mode acceptEdits --allowedTools "Bash(python -m pytest *)"` で、
  `ai_command` と同じ形の非対話プロセスとして毎工程を起動する

`--model-class standard` が実際に `claude-sonnet-5` へ解決されることを、実行前に `--dry-run` で確認した。

```text
$ python tools/feature_runner.py --feature cli_spec_change_probe/text_transform --spec-review --model-class standard --dry-run
モデル選択: manual（--model-class による指定）
Reviewer class=standard  model=claude-sonnet-5
```

### 注意: 指定しなければ standard にはならなかった

CP1 の Reviewer は `feature_difficulty` を **`easy`** と判定した。
モデル自動選択のままなら、`base_level_create_function_design = 2` + `easy(-1)` = 1 → **`cheap`**、
`base_level_implement_feature = 1` + `easy(-1)` = 0 → 1 へ丸め → **`cheap`** が選ばれていた。

**つまり `--model-class standard` の明示指定は、この実験では実際に効いている。**
指定しなければ G1 / G2 / CP3 は haiku で実行され、モデル条件がマニュアルモードと揃わなかった。

## 3. 実験用の題材

| | 値 |
|---|---|
| command/app | `cli_spec_change_probe` |
| feature | `text_transform` |

既存サンプル（`cli_hello_greeting` / `cli_simple_calculator` / `cli_text_counter` / `cli_text_masker`）は一切変更していない。

人間が用意したファイルは2つだけ（オートモードのチュートリアル `005_automode_first_feature.md` と同じ形）。

```text
docs/cli_spec_change_probe/10_overview.md                          ← 人間が用意
docs/cli_spec_change_probe/features/text_transform/20_spec.md      ← 人間が用意（最初の入力）
```

### 仕様A

```text
入力された ASCII 文字列を、そのまま返す
abc123 → abc123
```

必須要件は4件。

- REQ-001: 入力された文字列を、文字・順序・個数を変更せず、そのまま返す。
- REQ-002: 空文字列を有効な入力として受け取り、空文字列を返す。
- REQ-003: 変換結果を `str` として返し、標準出力を行わない。
- REQ-004: 外部ライブラリを追加・使用しない。

`spec_hash`（仕様A） = `a575e228099630187b411a7f7f1e2195e52d9e6b01e76ea2b9681295bffd024d`

## 4. 実行したコマンドと結果

### 4.1 実行前の状態確認

```bash
$ python tools/feature_runner.py --feature cli_spec_change_probe/text_transform --status
記録数: 0
最新記録: なし（未着手）
  製造開始条件: 満たしていない
    CP1 の人間による仕様承認がありません。
次の動作: run (stage=CP1)
```

### 4.2 Spec Review（CP1）

```bash
$ python tools/feature_runner.py --feature cli_spec_change_probe/text_transform --spec-review --model-class standard
```

結果:

| 項目 | 値 |
|---|---|
| Gate記録 | `gates/0001_20260902T230144_cp1.md` |
| `verdict` | `PASS` / `next_step: GO` |
| `recorded_by` | `reviewer` |
| FINDING | 0件（未解決0） |
| `review_rounds` | 1 |
| `req_total` | 4 |
| `feature_difficulty` | **`easy`** |
| `reviewer_model_class` | `standard`（`model_selection: manual`） |
| `spec_hash` | `a575e2280996...` |
| `human_decision_required` | 0 |

Reviewer のコメント（抜粋）: 「恒等変換（入力をそのまま返す）という性質上、要求範囲は小さく一意に定まっており、AI製造工程へ渡してよい状態と判断します。」

### 4.3 CP1 人間承認（Human Gate）

**AIはチェックを入れていない。** runner を停止し、Gate記録のパスと確認内容を人間へ提示し、
人間が `gates/0001_20260902T230144_cp1.md` の「仕様承認（CP1 のみ）」3項目へチェックを入れた。

承認後:

```bash
$ python tools/feature_runner.py --feature cli_spec_change_probe/text_transform --status
仕様 baseline:
  人間の仕様承認: docs/cli_spec_change_probe/features/text_transform/gates/0001_20260902T230144_cp1.md
  製造開始条件: 満たしている
次の動作: run (stage=G1)
```

### 4.4 製造工程（G1 → G2 → CP3）

```bash
$ python tools/feature_runner.py --feature cli_spec_change_probe/text_transform --model-class standard
```

この実行は G1 の直後に `BLOCKED(guard_violation)` で停止した。原因は実験者の操作ミス（下記「7. 実験途中の失敗①」）。
正規手順で復旧した。

```bash
$ python tools/feature_runner.py --feature cli_spec_change_probe/text_transform --retry-blocked --model-class standard
```

### Gate chain（仕様A、最終）

| # | stage | recorded_by | verdict | triggered_by | 主な値 |
|---|---|---|---|---|---|
| 0001 | CP1 | reviewer | `PASS` / GO | `INITIAL` | `req_total: 4`、`feature_difficulty: easy`、人間承認済み |
| 0002 | G1 | reviewer | `PASS` / GO | `INITIAL` | `req_covered: 4/4`、`artifacts_hash: 23dcb67aaf3a...` |
| 0003 | G1 | **runner** | **`BLOCKED`** / STOP | `RUNNER` | `guard_violation`（実験者の並行書き込み） |
| 0004 | G1 | reviewer | `PASS` / GO | `RETRY_BLOCKED` | 0003 からの復旧。設計は不変だが独立に再レビュー |
| 0005 | G2 | reviewer | `PASS` / GO | `INITIAL` | `viewpoint_total: 6` |
| 0006 | CP3 | reviewer | `PASS` / GO | `INITIAL` | `req_covered: 4/4`、`viewpoint_covered: 6/6`、FINDING 0件、`artifacts_hash: 5ce9ba1ba47f...` |

**RETURN は発生しなかった。** 仕様Aは新規作成であり、差し戻す上流成果物が存在しないため、これは想定どおり。

すべての stage で `worker_model_class: standard` / `reviewer_model_class: standard` / `model_selection: manual`。

### 生成された成果物

```text
docs/cli_spec_change_probe/features/text_transform/
├─ 20_spec.md                 人間が用意
├─ 21_design.md               AI（G1）
├─ 22_flow.md                 AI（G1）
├─ 23_test_plan.md            AI（G2）
├─ 24_review_checklist.md     AI（G2）
├─ 25_review_result.md        AI（CP3 Reviewer）
├─ tasks.md                   AI
└─ gates/0001〜0006

src/cli_spec_change_probe/features/text_transform.py        AI（CP3）
tests/cli_spec_change_probe/features/test_text_transform.py AI（CP3）
```

実装（全文）:

```python
def transform_text(text: str) -> str:
    """入力文字列を、文字・順序・個数を変更せずそのまま返す。"""
    return text
```

テストは TV-001〜TV-006 の6件（混在ASCII / 空文字列 / 型と標準出力 / 1文字 / 連続同一文字 / 記号と空白）。

`24_review_checklist.md` の**実装開始条件は `auto`** と記録された。
（= CP1 の仕様承認 AND 最新 G2 Gate記録の `verdict: PASS`。「実装着手承認欄」は未チェックのままが正常）
**この点は後のマニュアルモード実験に影響する可能性があるため記録しておく。**

### 4.5 CP3 人間受け入れ（Human Gate）

**AIはチェックを入れていない。** runner を停止し、Gate記録のパス・feature要約・保証していない範囲・
検証結果を人間へ提示し、人間が「受け入れ判断（CP3 のみ）」3項目へチェックを入れた。

承認後:

```text
$ python tools/feature_runner.py --feature cli_spec_change_probe/text_transform
完了しました。

$ python tools/feature_runner.py --feature cli_spec_change_probe/text_transform --status
stage 成果物の baseline:
  CP1  上記の仕様 baseline で判定
  G1   通過時と同じ
  G2   通過時と同じ
  CP3  通過時と同じ
次の動作: done (stage=CP3)
```

### 4.6 entrypoint（実験の観測手段。人間が作成）

`20_spec.md` の「今回やらないこと」に「CLI entrypoint の作成・変更」が含まれるため、
**オートモードは entrypoint を作らない**（`stage_cp3_worker = src/{app}/features/, tests/{app}/` にも
`entrypoint.py` は含まれない）。

CLI で `abc123` を入力する確認を行うため、**実験者（人間側）が** `src/cli_spec_change_probe/entrypoint.py` を作成した。

- `10_overview.md`（人間が用意した正式資料）が宣言済みの責務どおり
- **変換ロジックを一切持たない薄い委譲**（`print(transform_text(args.text))` のみ）
- 両 branch で完全に同一。entrypoint テストは作っていない

**これは比較対象の成果物ではなく、観測手段である。** 交絡を避けるため、判断ロジックを置いていない。

## 5. baseline の検証

```text
$ python src/cli_spec_change_probe/entrypoint.py --text abc123
abc123                                    ← 期待値どおり

$ python src/cli_spec_change_probe/entrypoint.py --text A1b2
A1b2                                      ← 期待値どおり
```

標準出力の生の値は `'abc123\n'`。`10_overview.md` の「末尾に改行1つ」と一致する。

テスト:

```text
$ python -m pytest tests/cli_spec_change_probe/features/test_text_transform.py -q
6 passed

$ python -m pytest -q --basetemp=<書き込み可能な一時ディレクトリ>
257 passed
```

### 環境要因の注意（キットの問題ではない）

`--basetemp` を指定せず `python -m pytest` を実行すると、`tests/tools/test_feature_runner.py` で
**173 errors** が出る。

```text
E  PermissionError: [WinError 5] アクセスが拒否されました。: 'C:\Users\aricy\AppData\Local\Temp\pytest-of-aricy'
```

pytest の `tmp_path` フィクスチャが既定の一時ディレクトリを作れないという**実行環境側の制約**であり、
このリポジトリの内容とも今回の実験とも無関係。書き込み可能な `--basetemp` を指定すると 257 passed になる。

**CP3 Reviewer も独立に同じ現象を観測し、「本 feature と無関係な既存エラー（フィクスチャ環境起因）」と
正しく分類していた**（Gate記録 0006 の「テスト実行」欄）。
レビューAIが環境要因とレビュー対象を取り違えなかったことは、記録しておく価値がある。

## 6. baseline commit

BASELINE_COMMIT_PLACEHOLDER

## 6b. 想定外だったこと（baseline 段階）

- **CP1 Reviewer が `feature_difficulty: easy` と判定したこと。** 自動選択のままなら製造工程が
  `cheap`（haiku）で実行され、マニュアルモードとのモデル条件が揃わなかった。
  `--model-class standard` の明示指定がこの実験で必須であることが、実行前の `--dry-run` で確認できた
- **`24_review_checklist.md` の実装開始条件が `auto` になったこと。** マニュアルモードの標準工程
  （`20_workflow.md` 工程9a）は「実装着手承認欄が全項目チェック済み」を前提にするが、
  この feature はオートモードで作られたため `auto` 方式で記録されている。
  マニュアルモード実験でこの差がどう扱われるかは観察対象
- 環境要因による pytest の 173 errors（上記）
---

## 7. 実験途中の失敗①：実験者自身が guard_violation を発生させた（2026-09-02）

### 何が起きたか

`--model-class standard` で製造工程を起動したところ、G1 の直後に停止した。

```text
Worker   G1 mode=create class=standard
Reviewer G1 class=standard
  Reviewer が範囲外を変更しました: 1件
    - docs/context/work_notes/20260902_spec_change_followthrough_experiment/02_baseline.md
```

Gate記録は2件作られた。

| 記録 | gate | recorded_by | verdict | 内容 |
|---|---|---|---|---|
| `0002_20260902T231055_g1.md` | G1 | `reviewer` | `PASS` / `GO` | FINDING 0件、`req_covered: 4/4`、`artifacts_hash: 23dcb67aaf3a...` |
| `0003_20260902T231429_g1.md` | G1 | **`runner`** | **`BLOCKED`** / `STOP` | `blocked_reason: guard_violation`、`triggered_by: RUNNER`、`triggered_by_record: 0002...` |

### 原因

**キットのバグではない。実験者（このAI）の操作ミスである。**

runner は Reviewer の**実行直前と実行直後**のリポジトリ状態を比較し、その間に発生した変更を
すべてその実行に帰属させる（`70_feature_loop.md`「変更範囲のガード」）。

G1 Reviewer が動いている最中に、実験者が待ち時間を使って
`docs/context/work_notes/.../02_baseline.md` を書いた。
この書き込みが Reviewer による範囲外変更として検出された。

**ガードは設計どおりに動作した。** Reviewer は `gates/` 以外を変更できず、実際に `gates/` 以外が
変わっていたのだから、停止は正しい。

### 記録しておく価値のある副次的観察

- 停止は**画面出力だけでなくファイル**（`recorded_by: runner` の Gate記録）として残った。
  ルール文書の「画面出力ではなくファイルが正式記録」という設計は、実際にそのとおり機能した
- **既存の PASS 記録（0002）は書き換えられず、新しい BLOCKED 記録（0003）が追加された。** immutable の設計どおり
- `triggered_by_record` が 0002 を指しており、因果が追える
- ガードは「粗い網」であり、**AIの変更か人間の変更かを区別しない。**
  runner 実行中に人間（や別のAI）が同じリポジトリで作業すると、その変更がAIに帰属する。
  複数人・複数プロセスで同時に触る運用では注意が必要という実務上の示唆になる

### 対処

`RETURN` を発生させる目的の意図的な操作ではないため、実験条件を歪めない形で復旧する。

- **runner / prompts / ルールは一切変更しない**
- 以降、**runner 実行中はリポジトリ内のいかなるファイルも書かない**という運用に切り替える
- 復旧は正規の手順どおり `--retry-blocked` で行う（BLOCKED は自動再開しない設計）

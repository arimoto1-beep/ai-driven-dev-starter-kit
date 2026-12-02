# project: feature オートモード（収束ループ）

## このファイルの目的

feature 単位の新規開発を、AIレビューと修正の収束ループで進める**オートモード**の設定を定めます。
stage、Gate、判定値、baseline、役割ごとの変更範囲、モデル選択、レビュー独立性、記録の場所を、このファイルが正本とします。

`tools/feature_runner.py` は、このファイルの「runner 設定ブロック」を読んで動作します。
**ルール文書と設定を同じファイルに置くことで、正本を1つに保ちます。**

## このファイルを読む作業

- `prompts/run_stage.md`（Worker）
- `prompts/review_stage.md`（Reviewer）
- オートモードで実装を行う作業
- Gate記録を読む作業
- モデル選択の設定を変更するとき

## このファイルに含めないもの

- 収束ループを許す上位原則、baseline の概念 → `docs/rules/core/20_approval_and_review.md`
- `GO` / `条件付きGO` / `STOP` の定義 → 同上
- レビュー結果の評価値（`OK` など4値） → `25_review_policy.md`
- マニュアルモードの標準工程 → `20_workflow.md`
- 成果物の配置と分類 → `10_document_structure.md`
- 各 stage で使う個別プロンプトの手順 → 対応する `prompts/*.md`

---

## オートモードとマニュアルモード

| モード | 進め方 | 使うもの |
|---|---|---|
| **マニュアルモード** | 人間が個別プロンプトを1つずつ実行する（従来どおり） | `prompts/create_*.md`、`prompts/implement_*.md`、`prompts/review_*.md` |
| **オートモード** | runner が各 stage で Worker と Reviewer を分離して起動し、Gate で判定する | `tools/feature_runner.py`、`prompts/run_stage.md`、`prompts/review_stage.md` |

- **既存の個別プロンプトは、マニュアルモードとしてそのまま維持します。** オートモードの導入で廃止しません。
- オートモードの Worker は、**手順を自分で定義せず、既存の個別プロンプトへ委譲します。** 成果物の作り方の正本は、引き続き個別プロンプトです。
- 途中でマニュアルモードへ降り、その後オートモードへ復帰できます。Reviewer は常に現在のファイルを読み直すため、人間が手を入れた状態でも判定できます。

---

## 人間側の仕様と、AI製造側の境界

**このオートモードで最も重要な境界は、CP1 です。**

```text
[人間側の仕様工程]
  20_spec.md                      ← AIが作成を補助してもよいが、確定させるのは人間
    ↓
  仕様レビュー（AI）              ← 何度でも単独実行できる
    ↓
  人間・PJ上位者・顧客のレビュー   ← runner の外の工程を含む
    ↓
  CP1：人間による仕様承認          ← ここで baseline が確定する
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[AI製造工程]
  Manufacturing Preflight          ← runner が製造開始条件を自動確認
    ↓
  21_design.md / 22_flow.md（G1）
    ↓
  23_test_plan.md / 24_review_checklist.md（G2）
    ↓
  実装・テスト（CP3）
    ↓
  CP3：人間による受け入れ
```

- **`20_spec.md` までが人間側の成果物です。** PJ上位者や顧客を含む人間側でレビュー・承認される対象です
- **`21_design.md` 以降は AI 製造側の成果物です。** 承認済みの `20_spec.md` を入力として生成します
- **CP1 を通過したあと、AIは承認済み仕様を超えて仕様判断を追加できません。** 不足を見つけたら、補完せず差し戻します

## stage と Gate

```text
CP1（仕様レビュー・仕様承認）  → Human Gate ... 仕様承認
G1（設計・処理フロー）         → AI Gate
G2（詳細設計・テスト設計）      → AI Gate
CP3（実装・テスト）            → Human Gate ... 受け入れ判断
```

| stage | 位置づけ | 主な成果物 | Gate種別 | Gate の問い |
|---|---|---|---|---|
| `CP1` | **人間側の仕様工程** | `20_spec.md` | **人間** | この仕様を AI 製造工程へ渡してよいか |
| `G1` | AI製造 | `21_design.md`、`22_flow.md` | AI | この設計で、テスト設計工程へ進めてよいか |
| `G2` | AI製造 | `23_test_plan.md`、`24_review_checklist.md` | AI | 実装AIが独自の仕様判断を追加せずに、コードとテストを書けるか |
| `CP3` | AI製造 | 実装、テスト、`25_review_result.md` | **人間** | この feature を完成成果物として受け入れてよいか |

AI Gate は `PASS` のとき人間を止めません。`BLOCKED` または `RETURN` のときだけ人間へ渡します。

**`CP1` より後の stage（`G1` / `G2` / `CP3`）を、まとめて製造 stage と呼びます。**

### CP1 は「設計レビュー」ではありません

CP1 で人間が承認するのは、**AIが設計・製造を始める前の仕様**です。`21_design.md` はまだ存在しません。

CP1 の意味は次のとおりです。

> ここまでが人間側で確定した仕様であり、
> ここから先の AI 工程は、この baseline を超えて仕様判断を追加してはいけない。

そのため CP1 の人間確認欄では、設計案ではなく**仕様上の決め**を提示します。

### 仕様レビュー（Spec Review）は単独実行できる

実際のプロジェクトでは、次のようなループが発生します。

```text
AIレビュー → 人間レビュー → PJ上位者レビュー → 顧客レビュー → 指摘反映 → 再AIレビュー
```

**人間承認そのものを runner に閉じ込めません。** 仕様レビューは製造 runner と独立して、何度でも実行できます。

```bash
python tools/feature_runner.py --feature <app>/<feature> --spec-review
```

- Worker を起動しません。**現在の `20_spec.md` を Reviewer が読むだけ**です
- 実行するたびに新しい CP1 Gate記録が作られます。過去の記録は残ります
- AIだけで解消できない問題は、勝手に決めず `BLOCKED(business_decision)` として人間へ返します

### Manufacturing Preflight

**runner は、製造 stage で Worker を起動する前に、製造開始条件を自動で確認します。**
人間が同じ確認を手作業で繰り返す必要はありません。

確認するのは次の3つです。

1. 仕様レビューが `PASS` していること
2. 人間による**仕様承認**が存在すること
3. **承認対象の `20_spec.md` と、現在の `20_spec.md` が同一 baseline であること**

条件を満たさない場合、**製造を開始しません。** `BLOCKED(spec_not_approved)` として停止します。

- Reviewer だけを動かす操作（`--spec-review`、`--review-current`、人間コメントによる再判定）は読み取りのため、この確認の対象外です
- 承認は「どの `20_spec.md` を承認したか」を表します。**最新の記録である必要はありません。** 内容が一致する承認が1件あれば製造へ進めます

#### baseline 同一性の確認方法

`20_spec.md` の内容ハッシュ（SHA-256）で判定します。

```text
runner が現在の 20_spec.md をハッシュ計算
        ↓
Reviewer へ spec_hash として渡す（AIは計算しない。転記するだけ）
        ↓
CP1 Gate記録の front matter へ記録される
        ↓
人間が承認欄にチェックを入れる
        ↓
製造開始時、runner が現在の 20_spec.md を再計算して照合
```

- **AIのハッシュ計算に依存しません。** runner が計算し、runner が照合します
- Reviewer が誤った値を記録した場合は照合が失敗し、製造が始まりません（安全側に倒れます）
- **承認後に `20_spec.md` を変更すると、その承認は自動的に無効になります。** 再レビューと再承認が必要です

---

## Gate 判定値

`verdict` は次の4値です。**この値は、次工程移行判定（`GO` / `条件付きGO` / `STOP`）を置き換えるものではありません。** 両方を Gate記録へ記録します。

| `verdict` | 意味 | `next_step` | 次の処理 |
|---|---|---|---|
| `PASS` | 収束済み。人間判断を要する項目がない | `GO` または `条件付きGO` | 次 stage へ。Human Gate なら承認待ちで停止 |
| `RETURN` | 問題が、通過済み Gate で baseline 化した成果物にある | `STOP` | `return_to` の stage から再実行 |
| `BLOCKED` | AIだけでは決められない | `STOP` | 理由を提示して停止 |
| `IN_PROGRESS` | 収束ループの途中（Gate判定はまだ出ていない） | 記載しない | Worker を `mode: fix` で起動し、再レビューする |

`条件付きGO` とする場合は、`docs/rules/core/20_approval_and_review.md` の6項目をすべて Gate記録へ明記します。

### `blocked_reason`

| 値 | 意味 |
|---|---|
| `business_decision` | 業務意図の決めが必要 |
| `tradeoff` | 複数案があり、選好は人間の領域 |
| `risk_acceptance` | リスクを受容するかの判断 |
| `non_convergence` | 収束ループまたは差し戻しが上限に達した |
| `guard_violation` | 変更範囲または保証範囲のガードに触れた |
| `missing_info` | 外部情報が不足している |
| `state_error` | 状態遷移を解決できない、または AI の実行が異常終了した |
| `spec_not_approved` | Manufacturing Preflight に失敗した（仕様未承認、または承認後に仕様が変更された） |

### runner が作成する Gate記録

**runner 自身が処理の継続を禁止した場合も、正式な Gate記録を新規作成します。**
画面出力ではなくファイルが正式記録であるため、停止の事実を画面だけに残しません。

| 停止の原因 | `blocked_reason` |
|---|---|
| Worker が変更範囲に違反した（**Reviewer は起動しない**） | `guard_violation` |
| Reviewer が変更範囲に違反した | `guard_violation` |
| 保護対象（Gate記録・制御系ファイル）が、許可された記録以外で変更された | `guard_violation` |
| Reviewer が承認欄にチェックを入れた、または承認見出しを重複させた | `guard_violation` |
| 収束ループが `max_rounds` に達した | `non_convergence` |
| 差し戻しが `max_returns_per_gate` に達した | `non_convergence` |
| 状態遷移を解決できない（`verdict` / `return_to` / `gate` が不正、承認見出しの欠落） | `state_error` |
| 新しい Gate記録の検証に失敗した（下記「新しい Gate記録の検証」） | `state_error` |
| Worker または Reviewer が異常終了した、または中断された | `state_error` |
| 前回の runner の実行が完了していない（強制終了など） | `state_error` |
| Manufacturing Preflight に失敗した | `spec_not_approved` |

- runner が作成した記録は `recorded_by: runner` を持ちます。Reviewer が作成した記録は `recorded_by: reviewer` です
- **`recorded_by` の値だけで、その記録を runner の記録として信頼しません。** 信頼の根拠は「runner が検証した記録以外は、保護対象に残らない」ことです（下記「保護対象と runner ロック」）
- **既存の確定記録は書き換えません。** 新しい記録として追加します
- **原因を解消しても、自動では再開しません。** 復旧には `--retry-blocked` の明示が必要です（下記「BLOCKED からの復旧」）

**Worker の変更範囲違反は、runner が `BLOCKED(guard_violation)` として記録し、Reviewer を起動せずに停止します。**
止めるかどうかは機械的に決まるため、AIの判断を待ちません。違反の一覧は runner の記録の「変更範囲のガード」に残ります。
**runner は変更を自動で巻き戻しません。** 通常の成果物の違反（例：範囲外のテスト補助ファイル）を残すか戻すかは、人間が判断して `--retry-blocked` で再開します。
保護対象の違反は、下記「保護対象と runner ロック」のとおり、元の状態へ戻すまで再開できません。

### `return_to`

`RETURN` のとき、戻り先の stage 名（`CP1` / `G1` / `G2`）を記録します。
戻り先の判定基準は1つです。**その修正が、通過済み Gate で baseline 化した成果物に触る必要があるか。**

| 触る必要があるもの | 判定 |
|---|---|
| 現在 stage の生成・更新対象だけ | stage 内で修正（Gate判定に出さない） |
| `23_test_plan.md`、`24_review_checklist.md` | `RETURN(G2)` |
| `21_design.md`、`22_flow.md` | `RETURN(G1)` |
| **`20_spec.md` の要求そのもの（人間が承認した仕様）** | **`RETURN(CP1)`** |
| 業務上どちらが正しいか決められない | `BLOCKED(business_decision)` |

同じ Gate へ `max_returns_per_gate` 回を超えて差し戻された場合は、`BLOCKED(non_convergence)` として人間へ渡します。

**`return_to` は、`stages` に含まれ、かつ現在の gate より厳密に上流の stage でなければなりません。** 自分自身や下流を指す `RETURN` は、runner が `state_error` として扱います（工程を飛ばさないため）。

**CP1 では `RETURN` を使いません。** CP1 は最上流の stage であり、戻り先がないためです。

- CP1 の成果物（`20_spec.md`）の中で直せるもの → stage 内の修正（`IN_PROGRESS`）
- 人間の業務判断が必要なもの → `BLOCKED(business_decision)` など
- `RETURN(CP1)` は、G1 以降の stage から「人間側の仕様工程へ戻す」場合にだけ使います

### 承認済み仕様の不足を見つけた場合

**AIが補完してはいけません。** 次の理由での仕様追加を禁止します。

- 「一般的にはこうだから」
- 「既存実装がこうだから」
- 「この方が自然だから」

コード上で都合のよい既定値・既定動作を追加することも、テストの期待値で仕様の代わりにすることも同じです。

`RETURN(CP1)` は**人間側の仕様工程へ戻す**という意味です。CP1 は Human Gate なので、runner は仕様承認待ちで停止します。
仕様を直したら `--spec-review` で再レビューし、承認し直してから製造が再開します。

---

## stage × role の変更範囲

**変更してよい範囲は、stage だけでは決まりません。役割（Worker / Reviewer）ごとに定義します。**

`<F>` は対象機能フォルダ（`docs/<command_or_app_name>/features/<feature_name>/`）を表します。

| stage | role | 生成・更新してよい（未baseline） | baseline 化済み（変更不可） |
|---|---|---|---|
| `CP1` | Worker | `<F>/20_spec.md`、`<F>/tasks.md` | — |
| `CP1` | Reviewer | runner が指定した Gate記録1件のみ | 上記以外すべて |
| `G1` | Worker | `<F>/21_design.md`、`<F>/22_flow.md`、`<F>/tasks.md` | **`<F>/20_spec.md`** |
| `G1` | Reviewer | runner が指定した Gate記録1件のみ | 上記以外すべて |
| `G2` | Worker | `<F>/23_test_plan.md`、`<F>/24_review_checklist.md`、`<F>/tasks.md` | `20_spec.md`、`21_design.md`、`22_flow.md` |
| `G2` | Reviewer | runner が指定した Gate記録1件のみ | 上記以外すべて |
| `CP3` | Worker | `src/<app>/features/`、`tests/<app>/` | `20_spec.md`〜`24_review_checklist.md` |
| `CP3` | Reviewer | runner が指定した Gate記録1件、**`<F>/25_review_result.md`** | 上記以外すべて |

**Reviewer が変更してよい Gate記録は、runner が指定した1件だけです。** 新規実行では新しい記録、`IN_PROGRESS` の修正ループでは既存の `IN_PROGRESS` 記録が指定されます。
ほかの Gate記録（過去の承認済み記録、runner の記録を含む）を作成・変更・削除すると、変更範囲の違反になります。
設定ブロックでは `{gate_record}` で表し、runner が記録のパスを決めた後に展開します。

**`20_spec.md` を更新できるのは CP1 の Worker だけです。** 製造 stage（`G1` / `G2` / `CP3`）の変更範囲には含まれないため、
承認済み仕様への書き込みは変更範囲ガードが機械的に検出します。

`20_spec.md` の baseline 化は、**Gate の `PASS` ではなく人間の仕様承認**によって成立します。この点だけ他の成果物と異なります。

### Reviewer が `25_review_result.md` を書くこと

CP3 の Reviewer だけは、Gate記録に加えて `25_review_result.md` を作成・更新します。
これは既存の feature 単体レビュー結果であり、`tools/quality_report.py` の集計対象です。

**これは「レビューAIは成果物を修正しない」という原則と矛盾しません。**

- `25_review_result.md` は**レビュー結果を記録するファイル**であり、レビュー対象の成果物ではありません
- core の「レビュー中・調査中は、**レビュー結果を記録するファイル以外を**変更しません」に沿っています
- Reviewer は、いかなる stage でも設計書・フロー・テスト計画・実装・テストコードを変更しません

### 2つの記録の役割分担

| ファイル | 役割 | 上書き |
|---|---|---|
| `25_review_result.md` | feature 単体レビューの**最終結果**（従来どおり） | する |
| `<F>/gates/<記録>.md` | その Gate 実行の**経過**（FINDING、修正、収束、判定） | **しない** |

役割が違うため、重複ではありません。

---

## Gate記録

### 配置と命名

```text
docs/<command_or_app_name>/features/<feature_name>/gates/
  0001_20260822T161400_cp1.md
  0002_20260822T163000_g1.md
  0003_20260822T171000_g2.md
  0004_20260822T180000_cp3.md
  0005_20260822T183000_g2.md
```

- 形式は `<連番4桁>_<タイムスタンプ>_<stage小文字>.md`
- 連番は feature 内で単調増加します。**記録は連番の数値順に並べます**（5桁以上になっても順序が崩れません）
- タイムスタンプは Gate 実行の開始時刻（`%Y%m%dT%H%M%S`）
- stage ごとのサブディレクトリは作りません。`gates/` 直下の `*.md` だけが Gate記録です（`gates/quarantine/` などのサブディレクトリは記録として読みません）
- 同名が存在する場合は末尾に `_2`、`_3` を付けます。**既存ファイルを上書きしません**

**最新の記録を一意に決められない状態では、runner は実行系の操作をすべて停止します。** 記録は作りません。判定は feature ごとに行います（別 feature と同じ連番があっても問題ありません）。

- 同じ feature の `gates/` に、同じ連番の記録が2件以上ある
- 名前が `<数字>_` で始まらない `*.md` がある
- Gate記録がシンボリックリンクである

### immutable の境界

- `verdict: IN_PROGRESS` の間だけ、同じファイルへラウンドを追記します
- **`PASS` / `RETURN` / `BLOCKED` のいずれかを書いた時点で immutable です。** 以後は書き換えず、新しい記録を作ります
- 例外は人間確認欄です。**人間だけ**が、確定後の記録へチェックと回答を記入します
- runner は、自分が起動した AI がこの境界を破ったことを検出し、元に戻すまで停止します（下記「保護対象と runner ロック」）

### front matter

**フラットな `key: value` のみを使います。入れ子とリスト構文を使いません。** リストはカンマ区切り、空値は未設定を表します。
この制約により、runner は外部ライブラリなしで front matter を読めます。

**runner は Markdown 本文を解析しません。** 状態遷移に使うのは front matter だけです。本文は人間向けです。

記録する項目は `docs/templates/gate_record_template.md` を参照してください。

### 新しい Gate記録の検証

Reviewer が終了したあと、runner は**その実行で指定した Gate記録1件**（新しい記録、または修正ループの `IN_PROGRESS` 記録）を検証します。
**検証の対象かどうかは、runner が指定したパスで決めます。** AI が記入した `schema` などの値では決めません。過去の記録は検証しません（旧形式の記録との互換性のため）。

| # | 条件 | 違反時 |
|---|---|---|
| V0 | 通常のファイルである（シンボリックリンクなどは受け入れない） | `guard_violation` |
| V1 | front matter を読める | `state_error` |
| V2 | `schema: gate_record/v2` である（新しい記録が旧形式を名乗ることを認めない） | `state_error` |
| V3 | `gate` が、起動した stage と一致する | `state_error` |
| V4 | `run_seq` が、runner が渡した値と一致する | `state_error` |
| V5 | `recorded_by` が `reviewer` である | `state_error` |
| V6 | `verdict` が4値のいずれか | `state_error` |
| V7 | `RETURN` なら、`return_to` が現在の gate より厳密に上流の stage である | `state_error` |
| V8 | ハッシュが runner の値と一致する（下表） | `state_error` |
| V9 | 承認見出し（`approval_heading_*`）が重複せず、**どの承認欄にもチェックが入っていない** | `guard_violation` |
| V10 | Human Gate の `PASS` では、その stage の承認欄があり、承認項目と `approval_items_hash` が runner の値と一致する | `state_error` |

V8 のハッシュは、**runner が Reviewer の起動直前に計算して渡した値**と照合します。Reviewer は転記するだけです。修正ループでの更新にも、`--review-current` による記録にも同じ条件を適用します。

| 項目 | 対象 stage | 確認すること | 同一性の意味 |
|---|---|---|---|
| `spec_hash` | 仕様 stage（CP1） | 記録の値が起動時の値と一致し、空でない。Reviewer の終了後に再計算しても同じ | Reviewer が審査した `20_spec.md` が、この記録（と後の人間承認）の対象そのものであること |
| `artifacts_hash` | `stage_<x>_artifacts` を持つ stage | 同上 | Reviewer が審査した成果物が、この記録の baseline そのものであること |
| `approval_items_hash` | Human Gate の `PASS` | 記録の値と、承認欄から計算した値が、テンプレートから計算した値と一致する | 承認項目が欠けたり変えられたりしていないこと |

検証に失敗した記録は受け入れません。runner は停止を記録し、その記録を元の状態へ戻すまで再開しません（下記「保護対象と runner ロック」）。

#### 承認項目の同一性（`approval_items_hash`）

- 承認欄の各チェックボックス行（`- [ ]` / `- [x]`）から、**チェック状態を除いた項目の文言**を取り出します
- 文言は前後の空白を除き、連続する空白を1つにまとめます
- 項目を並べ替えたうえで JSON 配列として連結し、SHA-256 を計算します。**チェックを入れても値は変わりません。** 項目の欠落・追加・文言の変更・重複は値が変わります
- runner は Gate記録テンプレートの承認欄から基準値を計算し、Reviewer へ渡します
- **人間が承認するときも、この値を確認します。** `approval_items_hash` を持つ記録は、承認欄から再計算した値が一致し、すべてにチェックが入っているときだけ承認済みとします。値を持たない過去の記録は、従来どおりの判定です
- 基準値は記録ごとに保存されるため、テンプレートの承認項目を将来変更しても、過去の承認は無効になりません
- **このハッシュは承認項目の同一性を確認するものであり、承認者本人の認証ではありません**

### 因果の追跡

| 目的 | 使う情報 | 使う主体 |
|---|---|---|
| 次に何をするか | `verdict`、`return_to`（**全stage横断で最新の1件**） | runner |
| なぜ再実行されたか | `triggered_by`、`triggered_by_record` | 人間、`--history` |
| どの記録を置き換えたか | `supersedes` | 人間、`--history` |

`triggered_by` の値は次のとおりです。

| 値 | 意味 |
|---|---|
| `INITIAL` | 通常の進行 |
| `RETURN` | 差し戻しによる再実行 |
| `HUMAN_NOTE` | 人間の自然文コメントによる再判定 |
| `MANUAL` | マニュアル介入からの復帰（`--review-current`） |
| `RETRY_BLOCKED` | BLOCKED からの明示的な再試行（`--retry-blocked`） |
| `REWORK` | 通過済み stage の明示的なやり直し（`--rework`） |
| `RUNNER` | runner 自身が停止を記録した |

**runner は stage 別の最新ではなく、全stage横断で最新の1件を読みます。** stage 別に読むと、`RETURN` の直後に差し戻し前の古い `PASS` を採用してしまいます。

`RETURN` の後は、通常の stage 順で再開します。`RETURN(CP1)` なら CP1 → G1 → G2 → CP3 と進みます。上流が変わった以上、下流も再検証が必要だからです。**特別な復帰経路を設けません。**

### 人間コメントからの再判定

Human Gate の記録に**未処理の人間コメント**（「気になる点」の自然文）がある場合、runner は**承認待ちより先に Reviewer を再起動します。**

```text
CP3 が PASS → 人間が「気になる点」へ自然文を記入 → runner を再実行
  ↓
Worker は起動しない。Reviewer だけが、現在の成果物とコメントを読む
  ↓
根拠つきで分類する
  ├─ 現 stage 内で修正できる → FINDING として記録し、収束ループへ
  ├─ RETURN(G2) / RETURN(G1) / RETURN(CP1)
  └─ BLOCKED(business_decision)
  ↓
新しい Gate記録として残す（既存記録は書き換えない）
```

**処理済みかどうかは、後続記録の `triggered_by_record` が自分を指しているかで判定します。**
確定済み記録へ処理済みマークを書き込まないため、immutable を保ったまま二重処理を防げます。

人間が新しいコメントを書きたい場合は、**最新の Gate記録**の「気になる点」へ記入します。

### BLOCKED からの復旧

**`BLOCKED` は自動では再開しません。** 原因を解消しても、runner をそのまま再実行すると同じ停止が続きます。
これは、AIが停止を勝手に無視して再開しないための設計です。

復旧は、人間が明示的に指示したときだけ行います。

```bash
python tools/feature_runner.py --feature <app>/<feature> --retry-blocked
```

```text
0001_..._g1.md   verdict: BLOCKED / blocked_reason: state_error
        ↓  人間が原因を解消し、--retry-blocked を明示する
0002_..._g1.md   同じ stage を再実行した新しい記録
                 triggered_by: RETRY_BLOCKED
                 triggered_by_record: gates/0001_..._g1.md
```

- **過去の BLOCKED記録は削除も上書きもしません。** immutable な履歴として残ります
- **最新の Gate記録が `BLOCKED` のときだけ受け付けます。** それ以外の状態で指定した場合は、誤操作としてAIを起動せずに停止します
- `blocked_reason` の種別（`state_error` / `guard_violation` / `non_convergence` など）では区別しません。原因を解消したかどうかを判断するのは人間です
- **ただし、保護対象の復元が終わっていない間は、`--retry-blocked` を含むすべての実行系の操作を受け付けません**（下記「保護対象と runner ロック」）
- 再試行の後は、通常のオートモードへ戻ります
- `--review-current` とは同時に指定できません

### 完成後の修正（通過済み stage の変更）

**Gate を通過した後に成果物を変更した場合、その stage 以降は再確認が必要です。**

戻り先は「誰が変更したか」ではなく、**どの工程で決める内容を変更したか**で決まります。
AIが生成した成果物を人間が直接変更することも許容します。

| 変更したもの | 戻る stage |
|---|---|
| 仕様・期待動作（`20_spec.md`） | `CP1` |
| 設計・処理方式（`21_design.md`、`22_flow.md`） | `G1` |
| 試験項目・試験観点（`23_test_plan.md`、`24_review_checklist.md`） | `G2` |
| 実装コード・テストコード | `CP3` |

#### 変更の検出方法

runner は、**stage の成果物の内容ハッシュ（SHA-256）を Gate記録へ残し、次回それを照合します。**
仕組みは `spec_hash` と同じで、**runner が計算し、runner が照合します。**

```text
runner が stage_<x>_artifacts のファイル群をハッシュ計算
        ↓
Reviewer へ artifacts_hash として渡す（AIは計算しない。転記するだけ）
        ↓
Gate記録の front matter へ記録される
        ↓
次回の実行時、runner が再計算して照合する
```

- 一致しない場合、その stage は**通過後に変更された**と判定します
- **`artifacts_hash` を持たない過去の Gate記録は「判定不能」として扱い、停止しません。** 既存 feature の後方互換のためです
- **新しく作成・更新する Gate記録では、`artifacts_hash` の欠落も不一致も認めません**（上記「新しい Gate記録の検証」の V8）
- `CP1` だけは `artifacts_hash` を使いません。仕様の baseline を成立させるのは Gate の `PASS` ではなく**人間の承認**であるため、既存の `spec_hash` と仕様承認で判定します

#### 検出したときの動作

**runner は自動で再実行しません。停止して人間へ渡します。**

```text
完成済み feature の 23_test_plan.md を変更 → runner を再実行
  ↓
G2 の成果物が G2 通過後に変更されていることを検出
  ↓
「完了しました」と言わずに停止し、G2 と下流（CP3）が再確認対象であることを提示する
```

自動で再開しないのは、**どちらの復旧をしたいのかを runner が判断できない**ためです。

| 状況 | 使う操作 |
|---|---|
| 人間が成果物を直した。**その内容を維持したい** | `--review-current <stage>`（Worker を起動しない） |
| **AIに作り直させたい** | `--rework <stage>`（Worker から再実行する） |

Worker を無条件に再実行すると、人間が直した内容を上書きする可能性があります。
この判断は人間の領域です。`BLOCKED` を自動再開しないのと同じ考え方です。

#### 下流の再実行

**どちらの操作でも、その stage の新しい Gate記録が「全stage横断で最新の1件」になります。**
そのため以降は通常の stage 順で下流が再実行されます。**特別な復帰経路を設けません。**

```text
--review-current G2  →  G2 の新しい PASS 記録
                          ↓ 最新記録が G2 PASS なので
                        CP3 を Worker から再実行
                          ↓
                        CP3：人間の受け入れ判断
```

#### 通過済み stage のやり直し（`--rework`）

```bash
python tools/feature_runner.py --feature <app>/<feature> --rework G1
```

- **Worker から再実行します。** その stage の成果物をAIが作り直します
- Gate記録に `triggered_by: REWORK` が残り、`supersedes` にその stage の直近の確定記録が入ります
- **過去の Gate記録は削除も上書きもしません。** 新しい記録として追加します
- 製造 stage を指定した場合も Manufacturing Preflight は働きます。仕様が未承認なら製造は始まりません
- `--rework CP1` を指定しても、**CP1 の人間承認は消えません。** 仕様レビュー後、承認待ちで停止します
- `--review-current` / `--retry-blocked` / `--spec-review` とは同時に指定できません

#### 3つの操作の使い分け

**用途が違います。混同しないでください。**

| 操作 | 前提 | Worker | 用途 |
|---|---|---|---|
| `--retry-blocked` | 最新が `BLOCKED` | 起動する | **停止からの復旧**。原因を解消したあとの再試行 |
| `--review-current <stage>` | 現在位置以前の stage | 起動しない | **現在の成果物の再確認**。人間の修正を維持したまま判定し直す |
| `--rework <stage>` | 現在位置以前の stage | 起動する | **通過済み stage のやり直し**。AIに作り直させる |

`--retry-blocked` は `BLOCKED` 専用です。完成後の修正には使えません（最新が `BLOCKED` でなければ拒否されます）。

**`--review-current` と `--rework` で指定できるのは、現在位置と同じか、それより上流の stage だけです。**
現在位置とは、通常の実行で次に扱う stage（`--status` の「次の動作」の stage）です。完了後は最後の stage です。
下流の stage を指定すると、必要な Gate や人間の承認を経ずに先へ進めてしまうため、AIを起動せずに拒否します。

| 状態 | 指定できる stage |
|---|---|
| CP1 の承認待ち | CP1 だけ |
| `RETURN(G1)` の直後 | CP1、G1 |
| 完了後 | すべて（従来どおり、完成後の修正に使えます） |

`--spec-review` は仕様 stage を対象にするため、常に指定できます。

**位置制限に加えて、実行する stage より上流の Gate をすべて通過していることを確認します。** 通過していなければ、AIを起動せず、記録も作らずに停止します。
`--retry-blocked`、`--review-current`、`--rework`、通常の実行、承認待ち・完了の判定のすべてが対象です。

- 仕様 stage は、人間の承認済みの記録があることを通過とみなします
- それ以外の stage は、`PASS` 記録があることを通過とみなします。`PASS` 記録がない（未通過）場合は停止します
- `artifacts_hash` を持たない旧形式の `PASS`（判定不能）は、通過とみなします（後方互換）

上流が未通過の場合は、`--rework <上流の stage>` などで上流から実行し直してください。

### マニュアル介入からの復帰

途中でマニュアルモードへ降りて成果物を直した場合、**Worker を再実行すると人間の修正が上書きされる可能性があります。**
そのため、Worker を起動せず現在の成果物をそのまま Reviewer へ渡す入口を用意します。

```bash
python tools/feature_runner.py --feature <app>/<feature> --review-current G2
```

- **Worker を起動しません。** 現在の成果物をそのまま Reviewer が読み直します
- Gate記録に `mode: manual`、`triggered_by: MANUAL` が残り、マニュアル介入からの復帰であることを追跡できます
- その stage の直近の確定記録が `supersedes` に入ります
- 以降は通常のオートモードへ戻ります

---

## 実装開始条件

`24_review_checklist.md` に「実装開始条件」の節を置き、どちらの方式で条件を満たすかを記録します。
**この記載により、後から読む人が、どちらの方式で実装が開始されたかを判別できます。**

| 方式 | 実装開始条件 | 承認の記録先 |
|---|---|---|
| `manual` | `24_review_checklist.md` の「実装着手承認欄」が全項目チェック済み | `24_review_checklist.md` |
| `auto` | **CP1 の仕様承認（現在の `20_spec.md` と同一 baseline）AND 最新 G2 Gate記録の `verdict: PASS`** | `<F>/gates/` の CP1 / G2 Gate記録 |

- 既定は `manual` です。**方式を記載していない既存の `24_review_checklist.md` は `manual` として扱います**（後方互換）
- `auto` の場合、「実装着手承認欄」は使用しません。未チェックのまま残ることが正常です
- 方式そのものを記載するのはAIです。これは事実の記録であり、承認ではありません
- **AIは、どちらの方式でも承認欄にチェックを入れません**

---

## モデル選択

モデルクラスは `cheap` / `standard` / `strong` の3つです。
**ルール文書とプロンプトには、実際のモデル名を書きません。** 実モデルは下記の設定ブロックだけに書きます。
**プロンプト自身がモデルを変更しません。モデルの選択は起動側の責務です。**

**標準はモデル自動選択です。** 利用者が役割ごとのクラスを決める必要はありません。

```text
プロンプトの基礎レベル  +  feature 難易度  =  最終レベル
        ↓
1 → cheap ／ 2 → standard ／ 3 → strong（1〜3の範囲へ丸める）
```

### feature 難易度

feature 全体の難易度を、**CP1 の仕様レビューで1回だけ**判定します。判定するのは CP1 の Reviewer で、
仕様レビューの一部として行います。**モデル選択のために別のAIを呼びません。**

| 値 | 補正 | 目安 |
|---|---|---|
| `easy` | `-1` | 要求が少なく、入出力と異常系が明確で、設計判断の余地がほとんどない |
| `normal` | `0` | `easy` / `hard` のどちらにも明確には該当しない（**迷った場合はこれ**） |
| `hard` | `+1` | 要求どうしが相互に影響する、異常系・境界条件が多い、または設計方式に複数案があり選択の余地が大きい |

- 判定結果は CP1 Gate記録の `feature_difficulty` に残します
- **G1 / G2 / CP3 では再判定しません。** 承認済み CP1 Gate記録の値を runner が読んで使います
- 通常進行、`fix`、`RETURN`、`--rework`、`--retry-blocked` でも再判定しません
- **`20_spec.md` を変更した場合だけ**、仕様承認が無効になり、再レビュー時の CP1 Reviewer が判定し直します
- `feature_difficulty` を持たない Gate記録は `normal` として扱います（従来の記録を壊しません）
- **CP1 を実行する時点では難易度がまだ確定していません。** CP1 の Worker / Reviewer は `normal` として選択します

### プロンプトの基礎レベル

**役割単位ではなく、実際に使うプロンプト単位で持ちます。** 値は設定ブロックの `base_level_*` です。
runner は `stage_*_prompts` に列挙されたパスのファイル名から `base_level_<ファイル名>` を引きます。

| プロンプト | 基礎レベル | 使う場面 |
|---|---|---|
| `create_feature_spec` | 2 | CP1 Worker |
| `create_function_design` | 2 | G1 Worker |
| `create_function_call_flow` | 1 | G1 Worker |
| `create_test_design` | 2 | G2 Worker |
| `create_review_checklist` | 2 | G2 Worker |
| `implement_feature` | 1 | CP3 Worker |
| `review_stage` | 2 | すべての stage の Reviewer |

- **1回の起動で複数のプロンプトを使う stage は、最も高いものに合わせます**（合計や平均は使いません）。G1 は `max(2, 1) = 2` です
- `base_level_*` が無い場合、実行時は `2` として継続します。設定漏れは自動テストで検出します

### 選択結果

| 実行対象 | 基礎 | `easy` | `normal` | `hard` |
|---|:---:|---|---|---|
| CP1 Worker | 2 | standard | standard | standard |
| CP1 Reviewer | 2 | standard | standard | standard |
| G1 Worker | 2 | cheap | standard | strong |
| G2 Worker | 2 | cheap | standard | strong |
| CP3 Worker | 1 | cheap | cheap | standard |
| G1 / G2 / CP3 Reviewer | 2 | cheap | standard | strong |

**`normal` は難易度補正が 0 のため、プロンプトの基礎レベルがそのままモデルクラスに反映されます。**

### 1回だけ固定したい場合

```bash
python tools/feature_runner.py --feature <app>/<feature> --model-class strong
```

- `cheap` / `standard` / `strong` のいずれかを指定します
- 指定した場合、**feature 難易度と基礎レベルは使いません。** Worker / Reviewer とも指定したクラスになります

### 選択の方式

**方式は2つだけです。**

```text
--model-class の指定あり  → model_selection: manual
--model-class の指定なし  → model_selection: auto（標準）
```

**実際に使ったクラスは Gate記録へ必ず記録します。**

モデルクラスは、役割（`design` / `build` / `review`）ではなく**プロンプト**に紐づきます。
コスト方針を変えたい場合は、`base_level_*` を調整してください。

---

## レビュー独立性

| レベル | 構成 | `review_independence` |
|---|---|---|
| L0 | 同一セッションでレビューする | `same_context` |
| L1 | 同一モデル・別プロセス（**既定**） | `separate_context` |
| L2 | 別ベンダーのAI | `separate_vendor` |

- runner は Worker と Reviewer を**毎回別プロセスとして起動します。** 会話履歴や思考過程を引き継ぐ経路が存在しないため、既定で L1 が成立します
- **Reviewer へ渡してよいもの**：正式資料、現在の成果物、Gate記録、レビュー観点、必要な設定
- **渡さないもの**：Worker の会話履歴、思考過程、設計意図の口頭説明、「問題ありません」という申し送り
- **判定はレベルに依存しません。** L1 でも `PASS` を出せます。複数AIサービスの契約を必須にしません
- L2 を使う場合も `prompts/review_stage.md` をそのまま渡します。判定基準はプロンプト内で自己完結させます

---

## 保証範囲の維持

**テストケース件数の単調性では判定しません。** parameterized test への統合や重複テストの整理で、件数は正当に減ります。

守るのは次の対応です。

| 指標 | 意味 |
|---|---|
| `req_total` | `20_spec.md` の必須要件（REQ-ID）の総数 |
| `req_covered` | G1以降で、いずれかの設計要素・テスト観点へ対応づいている要求の数。**CP1では空** |
| `viewpoint_total` | `23_test_plan.md` のテスト観点（観点ID）の総数 |
| `viewpoint_covered` | 対応するテストを持つ観点の数 |

stage ごとの評価開始点は次のとおりです。

- **CP1**: `req_total` のみ記録。`req_covered` / `viewpoint_total` / `viewpoint_covered` は空
- **G1**: `req_total` / `req_covered` を評価。観点系2項目は空
- **G2 / CP3**: 4指標すべてを評価

CP1では `21_design.md` 以降がまだ存在しないため、要求カバレッジを判定しません。要求と設計の対応づけはG1から評価します。

**評価対象になっている値が、直前の Gate記録より減っている場合、AI単独で進めません。** `BLOCKED(guard_violation)` として人間へ渡します。空値どうしは比較しません。

| 操作 | テスト件数 | 観点カバレッジ | 判定 |
|---|---|---|---|
| 3件を parameterized test へ統合 | 3 → 1 | 3 → 3 | 通る |
| 重複テストを整理して削除 | 5 → 4 | 4 → 4 | 通る |
| 落ちるテストを削除 | 5 → 4 | 5 → 4 | `BLOCKED` |
| アサーションを消して緑にする | 5 → 5 | 5 → 4 | `BLOCKED` |
| 要求を1つ削除 | — | 14 → 13 | `BLOCKED` |

---

## 変更範囲のガード

runner は、Worker と Reviewer の**実行直前と実行直後**のリポジトリ状態を比較し、**その実行によって発生した変更だけ**を判定対象にします。

- 実行前から存在する未コミット変更を、その実行の変更と誤認しません
- **実行前から変更されていたファイルへの追加変更も検出します**（パス集合ではなく内容ハッシュで比較するため）
- 既存の未コミット変更を壊しません（stash も reset も行いません）

- AI が異常終了した場合や中断された場合も、変更範囲を確認します

範囲外の変更を検出した場合、**runner が `BLOCKED(guard_violation)` を記録して停止します。** Worker の違反では Reviewer を起動しません。違反の一覧は runner の記録に残ります。
**runner は自動で変更を巻き戻しません。** 巻き戻すかどうかは人間が判断します。

このガードは粗い網です。個々のプロンプトの `## 変更してはいけないファイル` を置き換えるものではありません。**両方を満たす必要があります。**

---

## 保護対象と runner ロック

**runner が管理する AI の実行経路で、AI の誤りや指示違反によって人間の承認や必要な工程を飛び越えないようにする仕組みです。** 高度な改ざん防止を目的とするものではありません。

### 保護対象

次のファイルを**保護対象**とします。AI がこれらを（指定された Gate記録以外で）作成・変更・削除した場合、**元の状態へ戻すまで runner は再開しません。**
一覧は runner の中に固定で持ちます（設定ファイルの書き換えで対象を減らせないようにするため）。git の無視対象かどうかに関係なく、ファイルを直接読んで確認します。
シンボリックリンクは、参照先の内容ではなく「リンクであること」で比較します。同じ内容のリンクへ置き換えられても変更として検出します。

| 対象 | 理由 |
|---|---|
| 全 feature の `docs/*/features/*/gates/*.md` | 正式な Gate記録 |
| `tools/feature_runner.py`、`tools/cp3_review_html.py` | 検証の本体、承認判断に使う表示 |
| `docs/rules/` 配下（この設定ブロックを含む）、`tools/feature_loop.local` | ルールと Gate 設定（`feature_loop.local` は存在しないことも状態として扱う） |
| `prompts/` 配下 | AI への指示 |
| `docs/templates/gate_record_template.md` | Gate記録と承認項目の基準 |
| `AGENTS.md`、`CLAUDE.md`、`.gitignore` | AI の入口、変更範囲ガードの可視範囲 |

**通常の成果物の範囲違反は、従来どおり人間が復旧方法を判断します**（元に戻すまで止めることはしません）。

### runner ロック

runner は実行中、リポジトリ直下に `.feature_runner.lock/` を作ります（`.gitignore` 対象）。

| 中身 | 役割 |
|---|---|
| `lock.json` | 状態（`phase`）、runner と AI のプロセスID、保護対象の内容ハッシュ（正常な状態の一覧）、runner が書いた記録の一覧 |
| `before-<n>/` | **AI を起動する直前の保護対象の写し**（未コミットの人間承認を含む）。強制終了されても復旧に使えます |
| `written/` | runner が書いた記録の写し |

| `phase` | 意味 |
|---|---|
| `runner` | runner が動作中。AI プロセスはいない |
| `ai` | AI プロセスを起動した、または起動しようとしている |
| `blocked` | 保護対象の異常を検出し、復元を待っている |

- ロックは作成そのもの（ディレクトリ作成）で取得するため、**同時に起動しても取得できるのは1つだけです。** 取得できなかった runner は何も書かずに停止します
- `lock.json` は一時ファイルへ書いてから置き換えます。途中で中断しても、壊れた内容は残りません
- runner が記録を書くときは、**先に `lock.json` へ登録してから書きます。** 書き込み前に中断された場合と、書いた後に失われた場合を区別できます
- ロックの改変を検出するための比較基準は、**runner 自身が書いた内容だけ**で更新します。AI のプロセスID を記録するときも、それまでの改変を比較基準に取り込みません
- AI がロックを改変・削除した場合、runner は自分のロックであることを確認できたときだけ書き戻します。**別の runner のロック、または所有権を確認できないロック（`lock.json` がない、引き継ぎの途中など）には触れず、記録も書かずに停止します**
- 正常に終了したとき、承認待ちで終了したとき、runner 自身の判断で停止したとき（保護対象の異常がない場合）はロックを解放します
- 他の runner のロックを解除・更新しません。前回の runner が終了していることを確認できた場合だけ、引き継ぎます（引き継ぎ自体も1つの runner だけが行えます）

### 起動時の確認

実行系の操作（通常実行、`--retry-blocked`、`--review-current`、`--rework`、`--spec-review`）は、最初にロックを確認します。

| 状態 | 動作 |
|---|---|
| ロックなし | ロックを取得して続行 |
| 壊れている（`lock.json` がない・読めない・項目が欠けている、引き継ぎが途中で中断されている） | **ロック中として扱い、停止します。** 記録は作らず、自動では解除しません |
| `phase: runner` / `blocked` で、持ち主の runner が動作中、または判定できない | 停止します（別の runner が実行中） |
| `phase: ai` で、runner か AI のプロセスが動作中、または判定できない | 停止します。**AI の終了を確認できないうちは、復旧と判断しません** |
| `phase: ai` で、両方のプロセスの終了を確認できた | 「前回の実行が完了していません」を `state_error` として記録し、`blocked` として復元を確認します。記録する stage は、**ロックに残した実行中の stage** です（復元を確認していない設定からは決めません） |
| 復元の確認 | 現在の保護対象を、ロックに記録した正常な状態と**完全に**比較します。一致すればロックを引き継いで続行し、一致しなければ差分を示して停止します（記録もロックも変更しません） |
| `allowed` に登録した runner の記録が、書き込み前の中断で存在しない | 停止の記録を書き直してから、復元を確認します。**書き込み後に失われた記録**は書き直さず、`written/` の写しからの復元を求めます |

前回の異常終了の記録は、**ロックに残した feature（実際に異常終了した feature）** に作ります。今回指定された feature ではありません。

- ロックの feature が存在しない、またはロック内の Gate記録のパスがその feature のものではない場合は、記録先を確定できません。**どの feature にも記録を作らず、ロックにも書かずに停止します**（解除は人間の判断による例外操作です）
- 復元を確認してロックを引き継いだ後は、ロックの feature を今回の実行の feature に更新します。runner は、ロックの feature 以外の Gate記録を対象に AI を起動しません
- 異常終了した feature の最新の記録は BLOCKED になるため、その feature は通常実行では進まず、`--retry-blocked` などの明示操作で再開します

**AI の処理が正常に終わった場合だけ、指定した Gate記録の変更を受け入れます。** それ以外の保護対象の変更は、すべて元の状態へ戻す対象です。
復元が終わるまで、通常実行も `--retry-blocked` / `--review-current` / `--rework` / `--spec-review` も受け付けません。

### 人間による復旧の手順

1. runner（または `--status`）が示す差分の一覧を確認します
2. 新しく作られた不正なファイルは、`<F>/gates/quarantine/` などへ移す（証跡として残す。推奨）か削除します。`gates/` 直下以外は Gate記録として読みません
3. 変更・削除されたファイルは、`.feature_runner.lock/before-<n>/` の写し、または git から元に戻します
4. runner を再実行します。正常な状態と一致すれば、通常の `--retry-blocked` などで再開できます

**ロックを直接削除することは、通常の復旧方法ではありません。** 削除を防ぐ仕組みはありませんが、検証を回避する例外操作です。削除した場合、次の保証が失われます。

- 保護対象が実行前の状態へ戻ったことの確認（不正な記録や変更された制御系ファイルが残っていれば、以後の判定・承認・HTML表示に使われます）
- AI プロセスが終了したことの確認
- 中断の事実を `state_error` として記録すること
- 以後は、削除した時点の状態を正当なものとして扱います（「runner が検証した」という前提が「人間がそう判断した」に置き換わります）

ロックが壊れている場合は検証に使う情報がないため、例外操作でしか解除できません。実施した場合は作業メモに記録してください。

### 読み取り専用の操作

`--status`、`--history`、`--dry-run` は、**Gate記録を書かず、ロックの取得・更新・解除も行いません。** ロックの状態と復元が必要な差分を表示するだけです。
ロックが残っている間、`--status` は完了と表示しません。`tools/cp3_review_html.py` は、ロックが残っている間は生成を拒否します。

### 制約

- **複数の feature を並列に実行できません。** ロックはリポジトリで1つです
- **runner の実行中は、どの feature の Gate記録も、制御系ファイルも編集しないでください。** AI の変更として検出され、停止します
- 実行と実行の間に、人間が Gate記録（承認欄）や制御系ファイルを編集するのは自由です

### 保証する範囲と残存リスク

**保証の対象は、runner が起動した AI プロセスの実行経路です。** runner・設定・テンプレート・プロンプトが実行開始時点で改ざんされていないこと、導入時点の既存記録と、実行と実行の間の人間の編集を正当とみなすことを前提とします。

この範囲で、次を保証します。

- AI の処理が終わった時点で、新しい記録の承認欄は未チェックであり、承認項目とハッシュは runner の値と一致する
- AI が、指定された記録以外の保護対象を作成・変更・削除すれば、必ず停止し、証跡を残し、元に戻すまで再開しない。不正な記録は、承認・工程の判定・再開・ハッシュ照合・HTML表示に使われない
- 工程の移動は起動した stage と一致し、差し戻しは上流だけ、明示操作は現在位置以前の stage だけ
- 中断（強制終了を含む）は安全側に停止する

保証しないもの（残存リスク）は次のとおりです。

- **承認者本人の確認**（誰がチェックしたか、権限があるか、内容を読んだか）。`approval_items_hash` は承認項目の同一性の確認であり、本人認証ではありません
- runner の外での操作（対話中の AI、手動で起動した AI CLI、ほかのスクリプト）。実行と実行の間の変更は、人間の編集と区別できません
- AI が起動した**子孫プロセス**が、runner の確認後も動き続けること（runner が追跡するのは直接起動したプロセスだけです）
- AI がロックを削除し、その間に別の runner が起動してロックを取得した場合。後から起動した runner は、その時点の（AI が変更した可能性のある）状態を正常な状態として取得します。元の runner は別の runner のロックを壊さずに停止しますが、保護対象の状態は人間が確認する必要があります
- AI がロックや写しを書き換えた直後に runner が強制終了された場合（照合の基準そのものが信頼できません。git の管理下のファイルは git で確認できます）
- プロセスIDが再利用され、終了したプロセスを動作中と判定した場合（安全側に停止しますが、解除には例外操作が必要です）
- 保護対象以外で git の無視対象になっているファイル（`__pycache__` などの実行時ファイルを含む）
- 保護対象以外のシンボリックリンクの参照先の変更
- 実行中の外部の操作（人間の編集、ほかのツール）。検出はしますが、AI の変更として扱われます
- 承認欄の説明文の変更（検証するのはチェックボックスと項目の文言だけです）
- OS レベルの権限分離、悪意あるプログラムへの対策、電子署名は対象外です

---

## runner 設定ブロック

`tools/feature_runner.py` は、下のフェンス付きブロック（言語指定 `feature_loop`）だけを読みます。

- 1行1件の `key = value` です。入れ子とリスト構文を使いません
- `#` で始まる行はコメントです
- リストはカンマ区切りです
- `{app}` はコマンド/アプリ名、`{feature}` は feature 名、`{feature_dir}` は対象機能フォルダに置換されます
- `{gate_record}` は、runner がその実行で指定した Gate記録のパスに置換されます（`stage_*_reviewer` で使います）
- `tools/feature_loop.local` が存在する場合、同じ形式で上書きします（`.gitignore` 対象）

```feature_loop
# --- プロンプトごとの基礎レベル（モデル自動選択の基礎値。通常は変更しない） ---
# feature 難易度（easy=-1 / normal=0 / hard=+1）と足して 1〜3 へ丸め、
# 1=cheap / 2=standard / 3=strong を選ぶ。
base_level_create_feature_spec       = 2
base_level_create_function_design    = 2
base_level_create_function_call_flow = 1
base_level_create_test_design        = 2
base_level_create_review_checklist   = 2
base_level_implement_feature         = 1
base_level_review_stage              = 2

# --- モデルクラスへの実モデル割り当て（利用者が記入する。ここ以外にモデル名を書かない） ---
model_cheap    = <記入してください>
model_standard = <記入してください>
model_strong   = <記入してください>

# --- AI CLI の起動コマンド（カンマ区切りの argv テンプレート。shell を経由しない） ---
# {instruction} に指示文、{model} に実モデル名が入る。
# 例: claude,-p,{instruction},--model,{model}
ai_command     = <記入してください>

# --- ループ制御 ---
# CP1 が「人間側の仕様」と「AI製造」の境界。CP1 より後がすべて製造 stage。
stages               = CP1, G1, G2, CP3
human_gates          = CP1, CP3
max_rounds           = 3
max_returns_per_gate = 3

# --- 仕様 baseline（製造開始条件の確認に使う） ---
spec_stage           = CP1
spec_artifact        = {feature_dir}/20_spec.md

# --- レビュー独立性（Gate記録へ記録する値） ---
review_independence  = separate_context

# --- 人間確認欄の見出し（runner が承認状態と自然文を読む位置） ---
# human_gates に含めた stage には、対応する approval_heading_* が必要。
approval_heading_cp1 = 仕様承認（CP1 のみ）
approval_heading_g1  = 設計進行承認（G1 を Human Gate にした場合のみ）
approval_heading_g2  = 実装工程進行承認（G2 を Human Gate にした場合のみ）
approval_heading_cp3 = 受け入れ判断（CP3 のみ）
human_note_heading   = 気になる点（任意）

# --- stage × role の生成・更新対象 ---
# 20_spec.md を更新できるのは CP1 の Worker だけ。製造 stage からは触れない。
stage_cp1_worker   = {feature_dir}/20_spec.md, {feature_dir}/tasks.md
# Reviewer は runner が指定した Gate記録1件（{gate_record}）だけを変更できる。
stage_cp1_reviewer = {gate_record}
stage_g1_worker    = {feature_dir}/21_design.md, {feature_dir}/22_flow.md, {feature_dir}/tasks.md
stage_g1_reviewer  = {gate_record}
stage_g2_worker    = {feature_dir}/23_test_plan.md, {feature_dir}/24_review_checklist.md, {feature_dir}/tasks.md
stage_g2_reviewer  = {gate_record}
stage_cp3_worker   = src/{app}/features/, tests/{app}/
stage_cp3_reviewer = {gate_record}, {feature_dir}/25_review_result.md

# --- stage ごとに baseline 化する成果物（通過後の変更検出に使う） ---
# その stage の判定対象そのものだけを書く。tasks.md（作業メモ）と
# 25_review_result.md（レビュー結果）は baseline ではないので含めない。
# CP1 は人間の承認が baseline を決めるため、ここではなく spec_artifact で判定する。
stage_g1_artifacts  = {feature_dir}/21_design.md, {feature_dir}/22_flow.md
stage_g2_artifacts  = {feature_dir}/23_test_plan.md, {feature_dir}/24_review_checklist.md
stage_cp3_artifacts = src/{app}/features/{feature}.py, tests/{app}/features/test_{feature}.py

# --- stage ごとに Worker が委譲する既存プロンプト（マニュアルモードの正本） ---
stage_cp1_prompts  = prompts/create_feature_spec.md
stage_g1_prompts   = prompts/create_function_design.md, prompts/create_function_call_flow.md
stage_g2_prompts   = prompts/create_test_design.md, prompts/create_review_checklist.md
stage_cp3_prompts  = prompts/implement_feature.md
```

### 設定を変更する場合の注意

- `stages` と `human_gates` を変更する場合、`docs/rules/core/20_approval_and_review.md` の承認境界を満たせるか確認してください。**core の承認原則を緩和できません**
- `human_gates = CP1, G1, G2, CP3` のように stage を追加すると、その stage でも人間が停止します。慎重に運用したい場合の設定です。**`approval_heading_g1` / `approval_heading_g2` は既定で記入済み**で、Gate記録テンプレートにも対応する承認欄があります
- **`CP1` を `human_gates` から外さないでください。** CP1 は人間側の仕様と AI 製造の境界であり、外すと承認なしで製造が始まります。Manufacturing Preflight も成立しなくなります
- `spec_stage` と `spec_artifact` を変更する場合、`stage_<spec_stage>_worker` にその成果物が含まれているかを確認してください
- **`human_gates` に stage を追加する場合は、対応する `approval_heading_<stage小文字>` と、Gate記録テンプレートの承認欄を同時に用意してください。** 欠けている場合、runner は `BLOCKED(state_error)` として停止します
- `stage_*_worker` / `stage_*_reviewer` を広げる場合、上記「stage × role の変更範囲」の表と、対応する `prompts/*.md` の `## 変更してよいファイル` も同時に更新してください
- **`stage_*_reviewer` に `{feature_dir}/gates/` のようなディレクトリ指定を戻さないでください。** Reviewer が過去の承認済み記録を変更できるようになります
- 保護対象の一覧は runner に固定で持ちます。この設定ブロックでは変更できません（上記「保護対象と runner ロック」）
- **`stage_*_artifacts` に書いたファイルだけが、通過後の変更検出の対象です。** ここに無いファイルを変更しても検出されません。`stage_cp3_artifacts` の既定値は feature 1件ぶんの実装ファイルとテストファイルです。結合試験など複数ファイルを CP3 の成果物として扱うプロジェクトでは、ここを広げてください。ただし `src/{app}/features/` のようにディレクトリ単位へ広げると、**同じ app の別 feature を変更しただけでも変更ありと判定されます**
- `model_*` と `ai_command` は利用者の環境に依存します。**リポジトリへコミットしたくない場合は `tools/feature_loop.local` へ書いてください**
- `stage_*_prompts` へプロンプトを追加した場合は、対応する `base_level_*` も追加してください（自動テストで検出します）

---

## 変更する場合の注意

- **オートモードの導入を理由に、マニュアルモードの個別プロンプトを削除しないでください。**
- Gate記録を上書き方式へ変更しないでください。工程を後から追えることが、この方式の目的です。
- `verdict` の4値を増減する場合、`tools/feature_runner.py` の分岐と `docs/templates/gate_record_template.md` も同時に変更してください。
- `GO` / `条件付きGO` / `STOP` は core 固定です。`verdict` で置き換えられません。

---

## 関連するルール

- 収束ループを許す上位原則、baseline の概念 → `docs/rules/core/20_approval_and_review.md`
- Gate記録の配置と分類 → `10_document_structure.md`
- 承認欄の場所と更新権限 → `50_ai_permissions.md`
- レビュー結果の評価値 → `25_review_policy.md`
- マニュアルモードの標準工程 → `20_workflow.md`
- Gate記録のひな形 → `docs/templates/gate_record_template.md`
- runner の使い方 → `tools/README.md`

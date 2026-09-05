# 90 実験環境上の制約（実験結果とは分離して記録する）

**ここに書く事象は、モデルの仕様変更追従性能とは無関係である。**
Haiku 4.5 / Sonnet 4.6 の判定材料に含めてはならない。

---

## 90.1 サンドボックス下の `pytest` PermissionError

### 事象

Claude Code のツール実行シェル（サンドボックス下）から `python -m pytest` を実行すると、
pytest の一時ディレクトリを作成できず、173 件が `error` になる。

```text
PermissionError: [WinError 5] アクセスが拒否されました:
  'C:\Users\aricy\AppData\Local\Temp\pytest-of-aricy'

→ 173 errors
```

`--basetemp` を書き込み可能な場所へ退避すると **257 passed**（baseline の記録値と一致）。

```bash
python -m pytest -q --basetemp=<writable-dir>
# => 257 passed
```

### 子プロセスも制限を継承する

`tools/feature_runner.py` の `run_ai()` は `subprocess.run(argv, cwd=root)` で AI を起動する。
これを模した検証で、**子プロセスにも制限が継承される**ことを確認した。

```text
child exit code: 1
PermissionError present in child: True
```

### なぜ実験に影響するか

CP3 の Worker（`implement_feature.md`）と Reviewer はテストを実行する。
サンドボックス下で runner を起動すると、Worker / Reviewer が **173 errors を観測する**。

その結果、AI が次のように振る舞う可能性がある。

- 自分の変更が既存テストを壊したと誤認する
- 無関係な箇所を「修正」しようとする
- FAIL / RETURN と判定する

**いずれも仕様変更追従性能とは無関係な、環境由来の汚染である。**

### 採った対処

**runner の実行は人間の端末から行う。** Sonnet 5 arm も人間の端末から実行されており、
実行形態を揃えることで、この制約を実験条件へ混入させない。

キット側（`tools/feature_runner.py` 等）は一切変更していない。

### 実施結果（Haiku 4.5 arm）

対処のとおり、arm 1 の runner 実行は人間の端末から行われた。
Gate記録に `pytest` の失敗・権限エラーに起因する FINDING は記録されておらず
（全 Gate で `findings_open: 0` / `guard_violations: 0`）、**本制約は実験条件へ混入しなかった。**

なお、結果検証を Claude Code 側から行う際は引き続き回避策が必要である。

```bash
python -m pytest -q --basetemp=<writable-dir>
# => 257 passed   （回避策なしでは 173 errors）
```

`01_haiku45_result.md` に記載した「全体 257 passed」は、この回避策を用いて取得した値である。
**この数値の取得方法は、Haiku 4.5 の性能評価とは無関係である。**

### 位置づけ

- キットの不具合ではない
- Sonnet 5 arm には存在しなかった条件であり、**混入させてはならないもの**
- 改善候補ですらない（Claude Code 実行環境側の制約）

---

## 90.2 `core.autocrlf` を false へ変更した（Sonnet 5 arm との環境差）

### 変更内容

```bash
git config core.autocrlf false    # リポジトリローカル。system 設定は true のまま
```

**Sonnet 5 arm は `core.autocrlf=true` で実行された。** これは意図的な環境差である。

### 理由

`644f603` を checkout した際、生バイトが baseline 記録時と一致しなくなるため。実測値:

```text
autocrlf=true  で checkout -> spec_hash = d8d341b6...   （記録値と不一致）
autocrlf=false で checkout -> spec_hash = a575e228...   （記録値と一致）
```

改行コードは仕様変更追従性能と無関係なノイズであり、除去した方が比較が成立する。

### 実験開始前に検出・修正した実害

プリフライトで **G2 の `artifacts_hash` 不一致**を検出した。

```text
検出値   8931da9d...
記録値   6437bba8...
原因     24_review_checklist.md が worktree で CRLF だった
```

このファイルは `644f603` と `9254c1c` で内容が同一のため、**branch 切替では書き換えられず
CRLF のまま取り残されていた。** LF へ戻すと記録値に一致することを確認したうえで、
**当該1ファイルのみ** index から復元した（内容は HEAD と同一。差分ゼロ）。

他 86 個の CRLF ファイル（`prompts/` `tools/` 等）は、Sonnet 5 arm との環境差を
増やさないため**意図的に変更していない**。

### 派生して判明したこと（改善候補・未修正）

`git` の stat キャッシュにより、**CRLF へドリフトしたファイルを `git status` は
「変更なし」と報告する。** `git update-index --really-refresh` でも検出されなかった。

```text
git ls-files --eol  ->  i/lf  w/crlf   （実際は不一致）
git status          ->  0 changed      （検出されない）
```

既存記録（`05_comparison.md` 12.1）は「stale と誤検知される」としているが、実際は
**汚染された初期状態が通常の git 操作では可視化されない**点がより厄介である。

---

## 90.3 誘導なしの範囲についての限界（両 arm 共通）

`644f603` の tree には次が含まれており、**Worker / Reviewer が読むことは技術的に可能**である。

```text
docs/context/work_notes/20260902_spec_change_followthrough_experiment/01_hypothesis.md
docs/context/work_notes/20260902_spec_change_followthrough_experiment/02_baseline.md
docs/context/work_notes/20260902_spec_change_followthrough_experiment/README.md
```

`01_hypothesis.md` には「仮説2：AIが既存成果物に引っ張られた」
「既存コードに引っ張られないでください」等の文字列が含まれる。

- **Sonnet 5 arm も完全に同じ条件**であり、arm 間のパリティは保たれている
- ただし「誘導していない」と言えるのは**指示文の範囲まで**であり、
  リポジトリ内容まで含めた完全な遮断ではない
- これを是正すると Sonnet 5 arm とのパリティが崩れるため、**今回は変更しない**
- **arm 1 の作業メモを実行前に tree へ置かない**根拠でもある
  （Sonnet 5 arm に存在しなかった新しいリーク面を作らないため）

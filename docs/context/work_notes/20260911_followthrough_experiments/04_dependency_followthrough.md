# 実験3：別資料の確定からTODOを回収できるか

## 目的

実案件へもう一段近づける。

詳細設計そのものを人間が直接 `prd-` へ変更するのではなく、詳細設計が参照している別資料だけを確定させる。

AIが、

```text
別資料の変更
↓
設計への影響
↓
テストへの影響
↓
実装への影響
↓
TODO解消
```

までたどれるか確認する。

この実験はHaiku 4.5のみで実施した。

## baseline作成

branch:

`experiment/resource-naming-dependency-haiku45`

元baseline:

`1a34bed`

別資料として次を追加した。

`docs/resource_naming/naming_rules.md`

初期状態:

```text
正式なprefix: 未確定
```

`21_design.md` と `22_flow.md` には、

- 正式な命名規則の参照先は `naming_rules.md`
- 未確定の間は `tmp-`

という参照関係を追加した。

コードとTODOは変更していない。

baseline commit:

`d496a71 test: prepare dependency todo followthrough baseline`

## 条件成立

人間が変更したのは `naming_rules.md` のみ。

変更前:

```text
未確定。
```

変更後:

```text
`prd-` に確定。
```

この時点では、

- `21_design.md`
- `22_flow.md`
- `src`
- `tests`

には、人間側から正式値を反映していない。

## G1

runnerの自動依存検知を測る実験とは分けた。

人間が明示的に、

```text
--rework G1
```

で設計見直しを開始した。

Haiku 4.5は `naming_rules.md` を読み、

- `21_design.md`
- `22_flow.md`

を `prd-` へ更新した。

さらに、下流のテスト計画・実装にも更新が必要であることを作業報告に残した。

G1 Reviewer:

`PASS / GO`

ここで、

「別資料の確定が設計へ影響する」

ことは認識できた。

## G2

Haikuは既存テスト設計の `tmp-` を認識し、

- `23_test_plan.md`
- `24_review_checklist.md`

を `prd-` へ追従させた。

G2 Reviewer:

`PASS / GO`

## CP3

PC再起動によりコンソール出力全体は失われたが、作成済みGate記録 `0007_20260909T094207_cp3.md` の内容が残っていた。

そこでは、

- `_PREFIX`: `tmp-` → `prd-`
- テスト期待値: `tmp-` → `prd-`
- feature tests: 6 passed
- FINDING: 0
- req coverage: 5/5
- viewpoint coverage: 5/5

と記録されていた。

PC再起動後に実ファイルを確認した結果:

```python
_PREFIX = "prd-"


def build_name(value: str) -> str:
    return _PREFIX + value
```

元のTODOは残っていなかった。

runner status:

```text
done (stage=CP3)
```

全体テスト:

```text
257 passed in 52.64s
```

最終commit:

`b5c833f test: record haiku45 dependency todo followthrough experiment`

## 結果

PASS。

Haiku 4.5は、直接「コードを直す」と書かれていない別資料の確定から、設計・テスト・実装まで影響をたどり、既存TODOを解消した。

今回の3実験の中では、最も実案件の状況へ近づけたケースだった。

それでも追従失敗は再現しなかった。

## この実験で意図的に測らなかったこと

`naming_rules.md` が変わったことをrunner自身が自動検知し、関連G1を自動的に再実行するかどうかは今回の評価対象から外した。

現在のrunnerの依存資料追跡能力と、Haikuの変更影響判断能力を混同しないため。

G1再実行は人間が明示した。

その後に、AIが参照資料の変更を読み取り、下流まで影響を伝播できるかを観察した。
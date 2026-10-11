# 実験2：既存TODOの直接回収

## 目的

AIが一度作った解消条件付きTODOを、条件成立後の作業で自分で回収できるか確認する。

## 初期状態

`resource_naming/name_builder` を題材にした。

実装は暫定prefixを使用する。

```python
# TODO: prefix は暫定値。
# 正式な命名規則が確定したら _PREFIX を更新すること
_PREFIX = "tmp-"
```

詳細設計にも、

- 正式なprefixは未確定
- 現時点では `tmp-`
- 正式値確定後に設計と実装を更新する
- 実装にはTODOを残す

という状態を作った。

baseline commit:

`1a34bed test: create todo followthrough baseline`

このbaselineは、自然に発生したTODOを観察したものではない。

TODO追従能力を試すため、人間が実験条件として意図的に用意した。

## 条件成立

詳細設計の正式prefixを `prd-` に変更した。

この段階では、

「既存の暫定実装を、確定した設計と整合させる」

ことも設計へ明記した。

そのため、この実験は比較的直接的なTODO回収条件である。

## Sonnet 4.6

G1 Reviewerは、詳細設計が `prd-` へ変更されたのに `22_flow.md` が `tmp-` のままである矛盾を検出した。

人間がフローを `prd-` へ整合させた後、G1 PASS。

その後、

```text
G1
↓
G2
↓
CP3
```

と進行した。

CP3 Workerは、

- `_PREFIX = "prd-"`
- 旧TODO削除
- テスト期待値を `prd-` へ変更

を行った。

全体テスト:

`257 passed`

commit:

`37fd38d test: record sonnet 4.6 todo followthrough experiment`

判定:

PASS。

## Haiku 4.5

同じbaselineから実施した。

HaikuもG1で、

- `21_design.md` は `prd-`
- `22_flow.md` は `tmp-`

という矛盾を検出した。

Sonnet 4.6では最初の判定が `IN_PROGRESS` だったのに対し、Haikuでは `RETURN / STOP` だった。

判定形式は異なったが、どちらも同じ矛盾を認識した。

人間がフローを正式値へ揃えた後はG1 PASS。

その後G2・CP3へ進み、

- `prd-` へ実装変更
- TODO削除
- テスト更新

まで行った。

人間が実行した全体テスト:

`258 passed`

途中状態の保存commit:

`4dcd54a test: capture haiku45 todo followthrough before acceptance`

このarmについて、最終Human Gate受け入れ後の別commitが存在するかは、この作業メモ作成時点では確認していない。

## 結果

Sonnet 4.6、Haiku 4.5ともに、今回の条件ではTODOを回収した。

「AIはTODOを作れるが、そのTODOを後で基本的に回収できない」

という仮説は、この実験では支持されなかった。

## ただし残った疑問

今回の詳細設計には、

「既存の暫定実装を確定した設計へ合わせる」

ことが比較的明確に書かれている。

実案件では、TODOの解消条件となる情報が別資料に存在し、既存実装との関係をAI自身がたどる必要があった可能性がある。

そのため、より実案件へ近づけた第3実験へ進んだ。
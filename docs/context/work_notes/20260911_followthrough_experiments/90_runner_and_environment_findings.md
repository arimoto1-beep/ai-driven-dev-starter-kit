# runner・環境に関する副次的な発見

このファイルの内容は、モデルの仕様変更追従能力とは分離して扱う。

実験中に発生した事象だが、

- Haikuが追従できるか
- SonnetがTODOを回収できるか

の性能判定へ直接含めない。

## CP3 Human GateでReviewerが繰り返された件

TODO直接回収のHaiku 4.5 armで、CP3が一度PASSした後もReviewerが繰り返し実行され、Gate記録が複数追加された。

各Reviewerは、

```text
Human Gate待ち
```

と出力していた。

一部では `triggered_by: HUMAN_NOTE` として再レビューされていたが、人間側では実質的なコメントを追加していなかった。

原因は確定していない。

候補として、

- Human Noteの空欄・テンプレート判定
- Human Gate停止条件
- read失敗
- 当時readリトライ設定が存在しなかったこと

などが考えられた。

後の最終dependency実験では、runnerは正常に、

```text
await_human (stage=CP3)
```

で停止した。

したがって、最初の現象だけからrunnerの恒常的不具合とは断定しない。

## read失敗

実案件・実験双方で、read失敗が変更追従へ影響する可能性が話題になった。

重要なのは、

```text
readできなかった
```

ことと、

```text
変更がなかった
```

ことを混同しないこと。

read失敗時のリトライ、または明示的BLOCKEDは改善候補。

ただし、今回の実案件の追従失敗原因がread失敗だったことは確認できていない。

## pytest一時ディレクトリ問題

Windows環境でpytestの一時ディレクトリにPermissionErrorが発生した。

これはモデルが作ったコードの不具合ではなかった。

回避には明示的な `--basetemp` を使用した。

例:

```powershell
New-Item -ItemType Directory -Force "D:\work\_pytest_tmp" | Out-Null
$BASE = "D:\work\_pytest_tmp\<name>"
python -m pytest -q --basetemp "$BASE"
```

実験結果では、通常のコード不具合と環境エラーを混同しない。

## CRLF / artifacts hash

過去の実験で、Git上の内容差ではなくCRLF/LF等によってraw byte hashが変わり、stage成果物の変更として検出されるケースがあった。

repo-localで `core.autocrlf=false` を使用した経緯がある。

hash判定で改行正規化を行うかは改善候補。

## Gate front matter とUTF-8 BOM

最終dependency実験のHuman Gateで、人間がPowerShellの、

```powershell
Set-Content -Encoding UTF8
```

を使ってGate記録のチェックボックスを更新した。

その後runner statusが、

```text
[?] ? ?
理由: verdict が不正です: ''
```

となった。

原因は、Gateファイル先頭へUTF-8 BOMが付加され、front matter開始位置の `---` を正しく認識できなくなったことだった。

BOMなしUTF-8で書き直すことで復旧した。

```powershell
$Utf8NoBom = [System.Text.UTF8Encoding]::new($false)
[System.IO.File]::WriteAllText($Gate, $Text, $Utf8NoBom)
```

復旧後は、

```text
done (stage=CP3)
```

となった。

改善候補:

- front matter読み込み時にUTF-8 BOMを許容する
- 人間編集用コマンドをBOMなしUTF-8へ統一する

## Gateのモデル記録

Gateには、

```text
worker_model_class: standard
reviewer_model_class: standard
```

までは保存される。

一方、

```text
claude-haiku-4-5-20251001
```

などの実モデルIDはGate自体には残らない。

モデル比較・再現実験では実モデルIDが重要なので、Gate記録への追加は改善候補。

## AI利用量と実験コスト

実験では、AIを複数回起動することでサブスク利用枠を大きく消費した。

Human Gate待ちでの再レビューや、結果記録のための横断的な再調査など、成果物そのものには直接寄与しないAI呼び出しもあった。

会社環境では従量費用・予算管理が制約になる。

個人環境では、定額サブスクでも時間枠・使用量上限が制約になる。

そのためAI駆動開発では、

「品質をどう確保するか」

だけでなく、

「どの処理でAIを呼ぶ価値があるか」

もworkflow設計の対象になる。

同一artifacts hash、Human Gate待ち、状態確認のみ、といったケースではAIを呼ばず機械的に処理できる余地がある。
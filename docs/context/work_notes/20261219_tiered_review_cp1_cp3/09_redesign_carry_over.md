# 再設計：事前レビューで止めず、本格レビューへ申し送る

作成日: 2026-12-20

**この文書は作業の記録です。仕様の正本ではありません。** 現在有効な仕様は `docs/rules/project/70_feature_loop.md`「多段階レビュー」を確認してください。

- 対象: HEAD `74157ce`（main）からの未コミットの変更（第3回独立レビューに出した状態への、再設計）
- きっかけ: 第3回独立レビューは条件付きGO。残作業（判断シート記入後の実AI確認）の途中で、人間が設計を見直した

---

## なぜ再設計したか

第3回までの方式は、事前レビューが人間の判断を求めたときに、本格レビューの前で停止していた。再開するには、人間が `gates/tiers/draft/` の判断シートを探して記入し、専用のコマンド（`--proceed-to-full-review`）を実行する必要があった。

人間の指摘（2026-12-20）:

- 当初の目的は、品質基準を下げずに費用を抑えること。**多段階にするのはレビューであり、Gate ではない。** CP1 は CP1、CP3 は CP3 のまま
- 第3回までの方式は、事前レビューの後に、従来にない停止・記入・専用操作を増やしていた（Gate の多段化になっていた）
- 人間が見る・記入するのは、`gates/` 直下の最新の Gate記録に集約する
- **人間に、AI から AI への情報伝達を代行させない**
- 事前レビューだけで、正式な Gate通過や人間承認を成立させない

## 人間の決定（2026-12-20）

| No | 決定 |
|---|---|
| 1 | 未解決の事前指摘を、本格レビューの Reviewer へ渡す方式を採用する |
| 2 | 正式な Gate 判定（`RETURN` を含む）は、本格レビューの Reviewer が行う |
| 3 | 事前レビュー独自の合否判定をやめ、指摘ごとの対応先と状態を記録する |
| 4 | 事前指摘の修正が上限に達した場合は、残った指摘を申し送って本格レビューへ進む |
| 5 | `pre_tier_not_passed` は廃止し、実際の停止原因に応じて既存の停止理由を使う。詳細は内部記録に残す |
| — | 機械チェックの不合格・判定不能、ガード違反など、客観的に続行できない場合の停止は維持する |
| — | 申し送りが本格レビューの判断に与える影響は、別の実験課題として管理する（`experiments.md` の EXP-02） |
| — | KB-13 を含む無関係な既知バグの修正、新規機能の追加、過度なリファクタリングは行わない |

## 設計

```text
① 機械チェック ── 不合格 → Worker が直す（上限まで直らなければ停止）
        ↓ 合格
② 事前レビュー ── この stage で直せる指摘 → Worker が直す（上限あり）
        ↓ 残った指摘は、止めずに申し送る
③ 本格レビュー ── 正式な判定（PASS / IN_PROGRESS / RETURN / BLOCKED）は、ここだけ
        ↓ PASS
④ 人間承認（従来どおり）
```

### 事前レビューの下書き（`review_tier_draft/v2`）

- **合否（`result`）を書かせない。** `result`・`verdict`・`next_step` を書いた下書きは受理しない
- 指摘ごとに、状態（`未対応` / `対応済み` / `取り下げ`）と、**対応先**（`stage内` / 上流の stage 名 / `人間判断`）を書く
- 対応先は、正式な戻り先（`return_to`）と同じ考え方。ただし事前レビューの見立てにすぎず、戻り先と停止理由は本格レビューが決める
- 段階記録の `result` は、受理した指摘から runner が導く

| `result` | 条件 | runner の処理 |
|---|---|---|
| `PASS` | 未対応の指摘も、未確認の観点もない | 本格レビューへ。再利用の対象 |
| `FINDINGS` | 対応先 `stage内` の未対応の指摘がある | Worker に直させて前段をやり直す |
| `CARRIED` | 上のどちらでもない | 止めずに本格レビューへ。未対応の指摘を申し送る |

### 申し送り

- runner が、未対応の指摘だけを、保護対象の段階記録（`<試行>_<順番>_<stage>_carry.md`）へ写す
- ID は runner が付け直す（`P-001` …）。本格レビューの `F-...` と混ざらず、同じ試行の中で重複しない
- Reviewer へ渡すのは `pre_findings`（件数）と `pre_findings_record`（記録の場所）だけ
- **渡さないもの**: 事前レビューの結果、問題なしとした観点、未確認の観点、解決済み・取り下げの指摘、指摘の「状態」の行、事前レビューの段階記録の場所
- Reviewer は、申し送りの有無に関係なく全観点を確認し、指摘を1件ずつ、自分で根拠を確認して採否を書く。採用した指摘は自分の FINDING として記録し、従来の規則で判定する

### runner の検証（V11）

`pre_findings` が 1 以上の実行で、Gate記録の「事前レビューからの申し送り」を確認する。

- 節が1つある。今回申し送った ID が、欠けず・重複せずに書かれている。申し送っていない ID がない
- 指摘ごとに「指摘の要約」「採否」「根拠」が記入されている
- 「採否」が `採用（F-...）` か `不採用` のどちらか一方
- 採用した FINDING が、その Gate記録にある。状態が定義どおり
- **`verdict` が `PASS` のとき、採用した FINDING の状態が `未対応`・`BLOCKED` ではない**

### 前段で止まる場合

客観的に続行できない場合だけ。停止の理由は既存の値。

| 状況 | `blocked_reason` |
|---|---|
| 機械チェックが不合格で、Worker を起動しない実行だった／判定できない | `state_error` |
| 機械チェックが、前段の修正の上限まで直しても合格しない | `non_convergence` |
| 機械チェック・事前レビューAI・Worker が、許可されていないファイルを変更した | `guard_violation` |
| 下書きを受理できない、AI が異常終了した | `state_error` |

停止記録（`gates/` 直下）の本文に、理由と、次の操作（`--retry-blocked` / `--review-current`）を書く。front matter の `stopped_tier`・`stop_cause`・`tier_record` は、補助の情報として残す。

---

## 実装中に決めたこと（人間の確認待ち）

| No | 決めたこと | 理由 |
|---|---|---|
| 1 | 機械チェックの不合格で Worker を起動しない実行の停止理由は `state_error` | 既存の値のうち、「自動では続行できない状態」に最も近い。`non_convergence` は、修正を繰り返した場合にだけ使う |
| 2 | 機械チェックは、修正の上限に達したら停止する（申し送らない） | 人間の決定「機械チェックの不合格は停止を維持」に従う。試験が通らない成果物を、本格レビューへ進めない |
| 3 | 未確認の観点は、申し送らない（段階記録には残る） | Reviewer は、もともと全観点を確認する。「事前レビューが何を確認したか」を渡さない方針と一致させる |
| 4 | 事前レビューの結果を再利用するのは `PASS` だけ。`CARRIED` は再利用しない | 指摘が残っている結果を使い回すと、申し送りの記録と Gate記録の対応がずれる。費用は増えるが、安全側 |
| 5 | ~~申し送りの ID は、同じ試行の中で通し番号。Gate記録に前の回の ID が残っていても受け入れる~~ → **第4回独立レビュー（F-09）で見直した。** 申し送りの ID は、同じ試行の中で指摘ごとに変わらない。前の回の記載と採用は、消すことを受け入れない（`10_review4_fixes.md`） | 修正ループでは、同じ Gate記録を更新する。回ごとに別の ID を振ると、同じ指摘の採否が分かれ、前の回に採用した指摘が次の回に消えても検出できなかった |
| 6 | 申し送りの記録に、指摘の「状態」の行と、事前レビューの記録の場所を写さない | 状態は全件 `未対応` で情報がなく、本格レビューの FINDING の状態と紛れる。記録の場所は、事前レビューの判断を読ませないため |
| 7 | 事前レビューAIへ、「指摘の対応先に書ける値」を渡す | stage ごとに上流の stage が違う。低コストAIに推測させない |
| 8 | 旧形式の下書き（`review_tier_draft/v1`、状態 `要人間判断`）は受理しない | 互換の読み替えを持つと、検証が複雑になる。配布時の既定は無効で、下書きは一時ファイル |
| 9 | 過去の Gate記録の `blocked_reason: pre_tier_not_passed` は、読むだけなら支障がない（通常の BLOCKED として扱う） | 記録は書き換えない。試行用の複製で、`--review-current` で再開できることを確認する |

---

## 廃止・維持・転用

### 廃止

- `--proceed-to-full-review`、`--override-reason`、Action の種別 `proceed`
- 判断シート（`gates/tiers/draft/*_decisions.md`）と、その作成・読み取り・照合
- 段階記録 `..._override.md`、`..._decision.md`
- `blocked_reason: pre_tier_not_passed`、`triggered_by: PRE_REVIEW_OVERRIDE`、`review_flow: tiered_override`
- Gate記録の `human_decisions` と「人間判断の引き継ぎ」、Reviewer への `human_decision_record`
- 下書きの `result`・`findings_human`、状態 `要人間判断`、結果 `NEEDS_HUMAN`
- `stop_cause` の `findings`・`needs_human`・`conditions_changed`

### 維持

- 機械チェック（項目、pytest の4状態、毎回実行）と、**実行中の保護**（F-04）
- 下書きの形式検証（F-01・F-03・F-06）
- 段階記録・実行ログの保護、事前レビューAIの変更範囲
- 再利用の無効化条件（レビュー対象、上流の資料、レビュー基準、実行条件）
- 実行ログ、費用の集計、モデルクラスの規則、`max_pre_rounds`・`max_rounds` の数え方
- 配布時の既定は無効。設定しない stage の動作は従来どおり

### 転用

- F-05 の「引き継ぎの形式確認」→ 申し送りの採否の確認（`carry_problems`）
- F-02 の「指摘ごとに記入がなければ進めない」→ 記入するのは人間ではなく Reviewer。runner が、全件の採否と根拠を確認する
- F-07 の条件変更の検出 → 例外操作がなくなったため、事前レビューの再利用の無効化（もともとあった仕組み）だけが残る

---

## F-01〜F-07 の趣旨と、新しい方式

| 指摘 | 趣旨 | 新しい方式 |
|---|---|---|
| F-01 | 定義外の状態値を、未対応でないものとして数えて合格にしない | 維持。状態は3値。対応先にも同じ確認を追加（定義外を「Worker が直せる」と数えない） |
| F-02 | 理由を書くだけで、事前レビューの指摘を素通りさせない | 例外操作を廃止。未対応の指摘は必ず申し送られ、Reviewer の採否と根拠がなければ Gate記録を受け入れない |
| F-03 | 形式上の不備を、受理の前に検出する | 維持（schema、必須の節、観点の表）。合否を書いた下書きも受理しない |
| F-04 | 機械チェック（テストコードの実行）の変更範囲を守る | 変更なし。テストも変更なし |
| F-05 | 引き継いだ内容が、Gate記録から消えたり形だけになったりしない | 対象が申し送りに変わった。欠落・重複・未判定・根拠の未記入を検出。加えて、採用した指摘が未解決のまま `PASS` になることを防ぐ |
| F-06 | 観点名だけの行を、確認済みとして数えない | 変更なし |
| F-07 | 古い条件での判断を、条件が変わった後に使わない | 人間が記入する判断がなくなった。事前レビューの `PASS` の再利用は、条件が変われば無効（テストを、変更の種類6つで追加） |

---

## 自動テスト

人間の指示は「テストを先に作成する」。**実際の順序は、コードの変更を先に始め、その後でテストを書いた**（指示と違う順序になった）。代わりに、書き換えたテストを、再設計前のコード（第3回独立レビューに出した ZIP の内容）で実行し、失敗することを確認した。

| 実行 | 結果 |
|---|---|
| 書き換えたテストを、再設計前のコードで実行（`tests/tools/test_review_tiers.py` だけ。採用先の状態のテスト9件を足す前の版） | 156 failed / 85 passed / 1 skipped。**失敗には、下書きの書式（v2）を変えたことだけが原因のものも含まれる。** 再設計した動作のテスト（申し送り、停止しないこと、停止理由、廃止した操作）は、すべて失敗した |
| 再設計後、全件（Windows、Python 3.14） | **706 passed / 4 skipped**（481秒）。skip は従来と同じ4件（シンボリックリンクを作れない環境など） |

全件の件数は、第3回のときの 697 から 706 になった（`test_review_tiers.py` で、削除と追加の差し引き）。Linux では実行していない。

### 追加したテスト（`tests/tools/test_review_tiers.py`）

| 確認したいこと | テスト |
|---|---|
| 人間判断が必要な指摘があっても、不要な停止をしない | `test_finding_that_needs_human_judgement_does_not_stop_before_full_review` |
| Worker を起動しない実行でも止めない | `test_fixable_finding_is_carried_when_no_worker_runs` |
| 上限に達しても、本格レビューへ進む | `test_findings_left_at_the_fix_limit_are_carried_to_full_review` |
| 未解決の指摘が、漏れなく渡る。それ以外は渡らない | `test_every_open_finding_is_carried_and_nothing_else`、`test_unchecked_viewpoints_alone_do_not_stop_and_carry_nothing` |
| 申し送りの記録の保護 | `test_carry_record_is_protected`、`test_reviewer_cannot_rewrite_the_carry_record` |
| 欠落・重複・未判定・根拠の未記入、採用した指摘が未解決のままの `PASS` を受け入れない | `test_incomplete_carry_decisions_are_not_accepted`（19通り）、`test_reviewer_cannot_drop_the_carried_findings_from_the_record` |
| 採否が正しく書かれていれば受け入れる | `test_complete_carry_decisions_are_accepted`、`test_reasonable_spellings_of_carry_decisions_are_accepted`、`test_no_carry_section_is_needed_when_nothing_was_carried` |
| 採用した指摘が、従来の修正ループに入る | `test_adopted_finding_goes_through_the_normal_fix_loop` |
| 同じ試行の中で、ID が一意 | `test_carried_ids_stay_unique_within_an_attempt`、`test_current_carried_finding_cannot_be_answered_with_an_older_id` |
| `RETURN` が従来どおり処理される | `test_full_reviewer_return_is_handled_as_before` |
| 人間判断は、従来の `BLOCKED` で止まり、従来の操作で再開する | `test_human_judgement_stops_through_the_existing_blocked_verdict` |
| 人間は、最新の Gate記録だけで操作できる | `test_human_works_only_with_the_latest_gate_record`、`test_mech_stop_record_tells_the_human_what_to_do_next` |
| 機械チェックの異常時に、既存の理由で止まる | `test_mech_check_that_never_passes_stops_as_non_convergence`、`test_mech_stop_is_resumed_with_the_existing_operations`（既存の2件は、理由を `state_error` へ更新） |
| 下書きは合否を書けない。対応先の検証 | `test_draft_cannot_state_a_verdict`、`test_result_is_derived_by_the_runner`、`test_destinations_are_the_stage_itself_upstream_stages_and_human`、`test_undefined_destination_is_not_accepted`、`test_finding_needs_exactly_one_destination`、`test_upstream_destination_is_carried_at_cp3` |
| 条件が変われば、再利用しない | `test_f07_passed_pre_review_is_not_reused_after_review_conditions_changed`（6通り）、`test_pre_review_with_open_findings_is_never_reused` |
| 廃止した操作が残っていない | `test_exception_operation_no_longer_exists` |
| 文書の書式と、runner の確認が一致する | `test_documents_describe_the_carry_format_checked_by_the_runner`、`test_documents_list_the_same_states_and_kinds_as_the_code` |

### 削除したテストと理由

**機能そのものがなくなったために削除したもの。** 品質保証のために必要な確認は、上の表の新しいテストへ置き換えている。

| 削除したテスト | 理由 | 趣旨の引き継ぎ先 |
|---|---|---|
| 例外操作（`test_override_*` 10件、`test_stop_guidance_lists_the_recovery_options`） | `--proceed-to-full-review` を廃止 | 停止時の案内は `test_mech_stop_record_tells_the_human_what_to_do_next` |
| 判断シート（`test_f02_*` 16件） | 判断シートを廃止 | 「指摘を素通りさせない」は `test_incomplete_carry_decisions_are_not_accepted` ほか |
| 人間判断の引き継ぎ（`test_f05_*` 6件） | `human_decisions` を廃止 | 同じ形式確認を、申し送りに対して行う（上の表） |
| 例外操作の無効化（`test_f07_*` 5件） | 例外操作を廃止 | `test_f07_passed_pre_review_is_not_reused_after_review_conditions_changed` |
| `test_pre_review_needing_human_stops_before_full_review`、`test_pre_findings_without_worker_stop`、`test_pre_fix_rounds_are_limited`、`test_failed_pre_review_is_never_reused`、`test_validate_draft_accepts_consistent_drafts` | 停止する、という動作をやめた。合否を下書きに書かなくなった | 同じ場面を、止まらないことの確認として書き直した |

**変更していないテスト。** F-04（21件）、F-06（16件）、F-01・F-03（下書きの書式だけ更新）、保護、実行ログ、費用、モデルクラス、従来方式との互換。`tests/tools/test_feature_runner.py` と `tests/tools/test_cp3_review_html.py` は変更していない。

---

## 変更したファイル

| 種類 | ファイル |
|---|---|
| コード | `tools/review_tiers.py`、`tools/feature_runner.py` |
| テスト | `tests/tools/test_review_tiers.py` |
| ルール | `docs/rules/project/70_feature_loop.md`、`docs/rules/project/50_ai_permissions.md` |
| プロンプト | `prompts/prereview_stage.md`、`prompts/review_stage.md`、`prompts/run_stage.md` |
| テンプレート | `docs/templates/gate_record_template.md`、`docs/templates/review_tier_draft_template.md` |
| 説明 | `tools/README.md` |
| キット本体の管理 | `docs/kit_issues/KB-11.md`、`docs/context/kit_development/backlog.md`、`docs/context/kit_development/experiments.md` |
| 作業メモ | この文書、`README.md` |

`tools/cp3_review_html.py` は、再設計では変更していない。

## 実AIでの確認（2026-12-20）

試行用の複製（リポジトリの外）で、再設計後のファイルを使って実行した。元のリポジトリでは AI を起動していない。
事前レビューは Haiku（`cheap`）、本格レビューは Sonnet（`standard`）。**各1回の試行であり、ばらつきは把握していない。**
費用は `tools/claude_cost.py --runner-log` による API 換算の見積もり。

| No | 実行 | 事前レビュー | 本格レビュー | 時間 | 費用（見積もり） |
|---|---|---|---|---|---|
| 1 | CP3 `--review-current`（同梱サンプルの完成済み feature） | 指摘3件（対応先: `G2`・`人間判断`・`stage内` が各1）。3件とも申し送り | **PASS**。3件とも不採用（根拠つき）。うち1件の論点を、Gate記録の「判断してほしいこと」A に残した | 173.5秒 | $0.62 |
| 2 | CP1 `--spec-review`（未完成の仕様） | 指摘8件（すべて `人間判断`）。8件とも申し送り | **BLOCKED(business_decision)**。8件とも採用（F-001〜F-008）。「判断してほしいこと」A〜C の3件にまとめた | 114.1秒 | $0.50 |
| 3 | CP3 `--review-current`（テスト計画に、仕様と食い違う期待値を1か所仕込んだ） | 指摘4件（`G2` 3件、`人間判断` 1件）。未確認の観点2件。4件とも申し送り | **RETURN(G2)**。3件採用（F-001〜F-003）、1件不採用 | 185.3秒 | $0.70 |
| 4 | No.3 の後、オプションなしで `--once` | — | runner が、従来どおり G2 から自動で再実行した（`triggered_by: RETURN`）。Worker が計画を直し、G2 の Reviewer は `IN_PROGRESS`。ここで確認を終えた | 64秒 | 集計していない（G2 は実行ログの対象外） |

確認できたこと。

- 事前レビューに、人間判断が必要とされた指摘が残っていても、本格レビューの前で止まらなかった（No.1〜3）
- 低コストAI（Haiku）が、新しい下書きの形式（合否を書かない、状態と対応先）を3回とも守り、受理された
- 未対応の指摘が、件数どおりに申し送られた。Reviewer は、全件に採否と根拠を書き、V11 を通過した
- 不採用（No.1 の3件、No.3 の1件）と、採用（No.2 の8件、No.3 の3件）の両方が動いた
- 採用した指摘が、従来の判定に反映された（No.2 は `BLOCKED(business_decision)`、No.3 は `RETURN(G2)`）
- `RETURN` の後、runner が従来どおり戻り先から自動で再実行した（No.4）
- 人間が見るものは、`gates/` 直下の最新の Gate記録に集まっていた。`gates/tiers/draft/` に、人間が記入するファイルは作られなかった
- 旧方式の記録（`blocked_reason: pre_tier_not_passed`、未記入の判断シート）が残っていても、`--review-current` で再開できた

気づいた点。

- No.3 の Reviewer は、画面出力で「0012 は PASS で、TV-004 の誤りを見落としていた」と述べた。**これは事実と違う。** 誤りは、0012 の後に、確認のために仕込んだものである。Gate の判定には影響していないが、Reviewer が、渡されていない経緯を推測して書くことがある
- No.3 の Reviewer は、`RETURN` の記録にも「判断してほしいこと」を1件書いた。runner は、従来どおり `RETURN` で人間を待たずに再実行する（今回の再設計で変えていない動作）
- No.1 と No.3 で、Haiku が挙げた指摘は、回によって違った（3件と4件。重なるのは REQ-006 の確認先の1件）
- No.1 で不採用になった REQ-006 の確認先の指摘が、No.3 では採用された。**同じ指摘の採否が、回によって分かれた。** 申し送りが判断に与える影響とあわせて、EXP-02 で確かめる

確認していないこと。

- 事前レビューの `stage内` の指摘を Worker が直し、事前レビューをやり直す流れ（実AI）。No.1 の `stage内` の指摘は、Worker を起動しない実行だったため、申し送られた
- 前段の修正が上限に達して申し送る流れ（実AI）。自動テストでは確認した
- 採用した指摘を Worker が直して、同じ試行で `PASS` になる流れ（実AI）。自動テストでは確認した
- 事前レビューの指摘がない場合と、その再利用（実AI）
- 人間が、Gate記録の判断事項へ回答し、承認欄へチェックした後の進行（**AI は回答・承認を代行しない。** 試行用の複製の記録は、未記入のまま残している）
- Linux での実行

## 残っている課題

- 申し送りが、本格レビューの判断に与える影響（`experiments.md` の EXP-02）
- 費用を抑える効果の評価（EXP-01。今回の3回は、どれも事前レビューの分だけ費用が増えている）
- ~~「実装中に決めたこと」9件の可否~~ → 第4回独立レビューのときに、人間が回答した（2026-12-20）。No.5 は F-09 に合わせて見直し、それ以外の8件は採用
- ~~`06_migration_prompt.md` は、該当箇所だけを更新した。全体の見直しはしていない~~ → 最終整理で、全体を見直した（2026-12-20）

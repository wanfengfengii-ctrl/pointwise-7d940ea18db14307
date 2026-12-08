# 换钟试点的请求与回执

`POST /rounds` 可在原稿件旁带 `recovery_clock_id`，其值是首只钟的非空编号，冻结在甲席装载件中。启用时甲席只排一个发言段，乙席仍用原装载件。试点甲席在原 `/clock`、`/finish` 请求附 `clock_id`。没有换钟的试点可按原结段业务办理。普通场使用原表单。服务端读取受理拍，客户端登记钟代。每只钟的拍号只在本代比较。同拍上的显式启停按本站实际受理顺序解释，到截止的同拍先停。

| 办理方和入口 | JSON 请求 | 成功响应 |
| --- | --- | --- |
| 甲席 `POST /clock-checkpoint` | `round_id`、`segment_id`、`operation_id`、`clock_id` | 检查点原件含 `checkpoint_id`、`clock_id`、`tick` 和截至该拍已计的 `elapsed`。 |
| 甲席 `POST /clock-switch` | `round_id`、`segment_id`、`operation_id`、`checkpoint_id`、`new_clock_id`、`gap_min`、`gap_max` | 换钟原执含 `switch_id`、原 `checkpoint`、新钟 `new_clock_id`、换入拍 `tick`、`gap_min`、`gap_max`、`cutoff_tick` 和 `running`。 |
| 裁判 `POST /gap-rulings` | `round_id`、`operation_id`、`switch_receipt`、`gap_seconds` | 裁决原件含 `ruling_id`、`switch_id` 和 `gap_seconds`。随裁决保留原场、原发行、原席与原段。 |
| 甲席 `POST /apply-gap` | `round_id`、`segment_id`、`operation_id`、`clock_id`、`ruling` | 受理原执含 `ruling`、`clock_id`、受理拍 `tick`、`running` 和仍运行时的 `cutoff_tick`。如已停表，`cutoff_tick` 为空。 |

四项原执均可标明场、发行、席、段和办理号，按上表直接传递 JSON 对象。换钟采用不同于原钟的编号。检查点在本站仍运行且未到额时办理，本身不需要停表。此后已受理新的启停或新检查点，原点失去换钟资格，原件仍可复领。故障间秒数覆盖检查点至换入之间的连续发言，由现场给出非负整数界，满足 `gap_min <= gap_max` 且上界不超检查点的剩余段额。换钟成功即开始兑现确定可用的余秒。余额为零时，换钟原执的截止为换入拍，`running` 为 `false`。换钟后禁止旧钟首办，原执重投也不会恢复旧点或旧钟资格。待裁期间手动停表后，尚有确定可用余秒时仍可显式开表。

裁判对一个试点换钟只签一份裁决，现场凭原件入账。公布所采用的全服务策略，保留当前运行原截止用 `fixed` 表示，仅延长尚未到原截止的运行用 `extend` 表示。裁决释放的余秒在表已停时可由原开表入口再次使用。裁决是否赶上停表，以其在本站的受理为准。裁判签出原件时尚未到额，也可能在到额之后才送达。

正常办理返回 200，格式错误沿用 422。失格、同入口同号改参或相互冲突的办理返回 409。已受理的请求在失答或服务重开后用原入口及原参数复领原执。试点换钟后，裁决还没在本站入账时，当前钟首次 `/finish` 返回 202。入账后，据原结段规则核定能否结段。两端沿用原有独立库和受信操作者递交 JSON 的方式。

换钟后的甲席仍通过 `/finish` 得席报，再由 `/seat-reports` 核收。对应段的 `completion.elapsed` 为两钟实走加裁定秒数，另有 `recovery` 对象，含 `policy`、`switch_receipt`、`application`（本站落裁原执）和按发言发生顺序列出的 `clock_runs`。各条 `clock_runs` 含 `clock_id`、半开 `interval` 和可定位原执的 `source_ids`。启停及结段证据能够区分各自的钟代。核收必须从裁判端查到所引用的自身裁决原件，并凭现场受理原据复核时序、停表和总时限。席报与原件不一致返回 409。两席核齐后，原 `/volumes` 签册，赛册在 `sources.A[段号].recovery` 固定这段的换钟、故障间裁决和分钟实走出处，仍可用原件号复领。

## 例子

`sample-recovery.json` 给出甲席 10 秒的一场。旧钟从 10 走到检查点 13，新钟从 2 接续，故障间先报 1 至 4 秒，新钟首个截止为 5。裁定 1 秒在新钟第 3 拍落站时，两种口径分别在 5 或 8 停。第 5 或第 6 拍落站时，两种都在 5 停。如果随后直接结段，此时册件列旧钟 `[10,13)`、新钟 `[2,5)` 和裁定 1 秒，合计 7 秒。

`recovery_fixture.py` 的 `load_scenario()` 可读入该样例。用原 `tests.support.Match` 操作三端及原 `post_losing_reply`、`reopen`。普通拍用原手动钟的 `set` 推进。换表时用 `select_clock_reading(match, 'A', 2)` 把甲席的注入读数改为新表起拍，然后用 `set` 推进新表。直接运行 `python3 -B recovery_fixture.py` 会用内存库执行 V1 对照，展示普通首执、单钟回拨拒绝、拍号平移后的截止及两席正常封册。

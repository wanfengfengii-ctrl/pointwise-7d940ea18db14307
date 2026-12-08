# 青榆社区辩论赛计时与赛册

主持冻结两席的发言顺序和时限。两名计时员各自装载原件，按本站时钟开表、停表和结段。裁判收回两席结席清单，按原执复核实走用时，签发可按号复查的赛册。

## 运行

需要 Python 3.11，使用标准库。从项目根目录执行。

```sh
python3 -B check_project.py
python3 -B demo.py
```

`check_project.py` 是平台物化时提供的完整回归入口。也可用 `python3 -B -m unittest discover -s tests -t .` 直接运行测试包。演示读取 `sample-round.json`，用三个真实环回 HTTP 服务及独立临时库办理一场比赛。它按样例中的段次和时限执行，停办和断言失败都会反映在退出状态上。默认 Q17 的甲席两段实计 3、4 秒，乙席两段实计 2、1 秒。输出包含额度截止、复领、欠席补齐及按原号读回的实际结果。

可在三个终端分别启动持久服务。服务仅监听 `127.0.0.1`，以现场受信操作者递交的原件核账。甲席换钟试点通过 `--recovery-policy fixed|extend` 选择全服务统一的续讲口径，缺省为 `fixed`。

```sh
python3 -B -m record.desk_http --db desk.sqlite3 --port 8760
python3 -B -m seat.site_http --seat A --db seat-a.sqlite3 --port 8761 [--recovery-policy fixed]
python3 -B -m seat.site_http --seat B --db seat-b.sqlite3 --port 8762
```

一个席位库绑定一个本站身份。服务重开时沿用原库并保留已受理内容。现场命令用同一系统启动周期内的单调整数秒作受理拍。自动回归注入各席独立的单调时钟，按确定的拍办理并重开原库。不同席的拍只解释各自现场。

## JSON HTTP

正常响应为 200，错误响应包含 `error`。格式不合法返回 422。本表中的原件可直接从上一接口相应字段取得。

| 服务及入口 | 请求字段 | 响应和业务错误 |
| --- | --- | --- |
| 编排台 `POST /rounds` | `round_id`、`seats`。席键为 `A`、`B`，各含按序的 `{segment_id, seconds}`。 | `round_id`、`edition_id`、`seat_order`、`packs`。同席段号唯一，时限为正整数秒。有效改稿重投复取原件，非法稿件返回 422。 |
| 现场 `POST /install` | `seat`、`pack`。`pack` 来自发行的 `packs[seat]`。 | 场、发行、本站及 `current_segment`。异席、异发行或更改同一发行的原件返回 409。原件重投返回当前进度。 |
| 现场 `POST /clock` | `round_id`、`segment_id`、`operation_id`、`action`，动作为 `start` 或 `stop`。 | 固定计时首执，含 `tick`、`elapsed`、`running`、`interval`、`exhausted_at` 和原执归属。不合法启停、非在办段或改参返回 409。 |
| 现场 `POST /finish` | `round_id`、`segment_id`、`operation_id`。 | `completion`、`next_segment`、`report`。末段返回完整报告，未到末段时 `report` 为空。在跑时结段、越段或改参返回 409。 |
| 裁判台 `POST /seat-reports` | `round_id`、`report`。 | `acceptance_id`、`missing_seats`、`accepted_count`。错场、错席、错发行、欠原执、用时不符及冲突清单返回 409。原件重投返回原核收号及现时欠席。 |
| 裁判台 `POST /volumes` | `round_id`。 | `status` 为 `pending` 时列出欠席且 `volume_id` 为空。齐备后返回 `sealed` 赛册。未知场次返回 404。 |
| 裁判台 `GET /volumes/{id}` | 路径中的正式件号。 | 冻结赛册。未知件号返回 404。 |
| 甲席 `POST /clock-checkpoint` | `round_id`、`segment_id`、`operation_id`、`clock_id`。仅换钟试点。 | 检查点原件，含 `checkpoint_id`、`clock_id`、`tick`、`elapsed`。失格或非在办返回 409。 |
| 甲席 `POST /clock-switch` | `round_id`、`segment_id`、`operation_id`、`checkpoint_id`、`new_clock_id`、`gap_min`、`gap_max`。 | 换钟原执，含 `switch_id`、`checkpoint`、`cutoff_tick`、`running`。界非法、原点失格或重复换钟返回 409。 |
| 甲席 `POST /apply-gap` | `round_id`、`segment_id`、`operation_id`、`clock_id`、`ruling`。 | 落裁受理原执，含 `running` 与 `cutoff_tick`（已停表为空）。 |
| 裁判台 `POST /gap-rulings` | `round_id`、`operation_id`、`switch_receipt`、`gap_seconds`。 | 裁决原件，含 `ruling_id`、`switch_id`、`gap_seconds`。越界或同换钟重复裁决返回 409。 |

换钟试点的 `/clock`、`/finish` 额外携带 `clock_id`；试点稿件在 `/rounds` 附 `recovery_clock_id`，且甲席只排一段。换钟后裁决未入账时 `/finish` 返回 202。请求与回执的完整字段以 `CLOCK_RECOVERY.md` 为准。

通过 `/rounds` 提交 `sample-round.json` 即可取得样例装载件。两个现场写入口分别以本站操作号查询原办理结果，同参复领返回首办响应。报告和赛册中的区间以 `[起拍, 终拍]` 数组编码，按半开区间解释。受理拍可以晚于停表的有效终点，暂停空档不计。同拍启停保留零长度区间。自然到额时表已有效停止，后续停表或结段固定该截止拍。赛册的 `seats` 保留正式顺序，`sources[seat][segment_id]` 保存对应核收号和原计时、终结证据。

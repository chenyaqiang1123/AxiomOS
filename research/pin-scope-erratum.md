# Pin-scope ERRATUM：计数勘误与适用边界

## 结论

本说明是独立 **ERRATUM**，不修改冻结方案、归档或原报告，不重跑旧数据，也不新增测量。冻结的
`benchmark/pin-scope-plan.md` 与 360 行归档保持原样；归档为 291,967 bytes，SHA-256
`811b174d3c75441c9c0dc097ebf6ae0afc9f85c6f714fd33351ae5e0eed1ae23`
（`research/pin-scope.md:5-8`）。勘误不能把 H1 改称 PASS，也不能把反例改写成支持。

| 判据 | 结论 | 依据 |
|---|---|---|
| H1 安全部分 | 成立 | 40 行 scoped 内，`pin_atomic_use`、`pin_atomic_cond`、未 pin 的 `use_atomic` 均为 0 wrong、0 合法拒绝、0 leak（`research/pin-scope.md:10-28`） |
| H1 完整合取判据 | **counterexample** | `pin_auto` 与 `pin_cond_release` 均为 11 wrong，但冻结 item 3 预测 8；预注册条款是合取关系（`benchmark/pin-scope-plan.md:54-61`；`research/pin-scope.md:29-36`） |
| H2a 延迟撤销 | 成立 | S08/S09 的五条路径各 8 行中 6 wrong；前三个 pre-U cuts 均 wrong，U 时仍不可见，释放后收敛（`research/pin-scope.md:17,38-43`） |
| H2b | 不成立 | N03 是 `crash_never_release`，不能同时自动/条件释放；N04 没有身份写者，starvation steps 为 0（`research/pin-scope.md:45-49`） |
| H2c | 不成立 | X01 无 wrong；X02 的两条 unguarded 路径有 wrong，原子路径拒绝无效前提（`research/pin-scope.md:49-54`） |

## H1 item 3：8 → 11

冻结预测中 `pin_auto` 的 8 个 wrong 是设计备忘录计数错误。实测的正确分解是：

`8 − 2(S11) + 3(before_v: S06/S07/S12) + 2(S12 after_v/after_r) = 11`

S11 的四个 cuts 在权威真值下均有效，因此少 2；S06、S07、S12 的三个 `before_v` 行在授权
失效后仍交付 `A`，而 S12 的 `after_v`/`after_r` 再加 2（`research/pin-scope.md:29-35`）。
这不是实现偏离，也不是冻结计划变更。两条非原子 pin 路径的 wrong 数相等仍成立，但 item 3
不成立，所以 H1 作为合取判据整体仍记为 **counterexample**。

## H2 反例与条件释放代价

S08/S09 验证的是有界延迟撤销：每条路径均为 6/8 wrong。前三个 cuts 的 lag 分别为 S08=1、
S09=2；`after_u` 排空修正后为 S08=2（delta 1）、S09=3（delta 2）。原实现没有排空
`after_u` 阻塞的合作身份写，曾留下 24 个正常行未应用；修正后完整重跑全部 360 行，正常范围内
断言 `unapplied_write=0`（`research/pin-scope.md:38-43,56-63`）。本 ERRATUM 不再重跑该归档。

16 行 negative 分层中，四条 pin 路径 `pin_auto`、`pin_cond_release`、`pin_atomic_use`、
`pin_atomic_cond` 的 `refs_leak` 依次为 10/13/10/13，`release_rejected` 依次为 0/3/0/3；
四者 starvation steps 均为 12。未 pin 的 `use_atomic` 三项均为 0（`research/pin-scope.md:18-22`）。
条件释放把部分错误释放转换成拒绝并保留引用，并不消除授权撤销后的 wrong。

## 契约关系与边界

该证据仅覆盖冻结的单进程、确定性整数调度、SQLite/WAL 模型；它不是 v0.4 验收、生产安全、
真实崩溃恢复、并发概率或性能结论（`research/pin-scope.md:69-83`）。C10 要求把 pin 描述为仅推迟
合作写者身份写的协议：授权撤销不等待引用，条件释放必须守卫 `done=1`、原复合身份和
`refs>0`（`research/validity-contract.md:164-172`）。上述 N03/N04/X01/X02 正是这些前提的边界。

pin 也不消除使用后的因果窗口。C13 规定 U2 重验只能缩小、不能消除 U2 决策到 effect 的
TOCTOU；同理，U/U2 后提交的撤销需要新的校验边界，不能由持有 pin 推导为安全
（`research/validity-contract.md:191-206`）。因此本说明保留原 counterexample、冻结判据与归档，
只纠正口径；**不重跑**、不改代码、不增加证据。

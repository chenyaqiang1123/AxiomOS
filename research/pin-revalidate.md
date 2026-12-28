# pin-revalidate 组合实验结果

## Decision

**H27：SUPPORTED（仅限冻结模型）。** 归档的 288 个单元逐项复现预注册
`EXPECTATIONS_JSON`，无偏差。组合路径 `pin_revalidate_u2_auth` 与
`pin_revalidate_u2_barrier` 在 H1 中同时达到 U 点错误交付为 0、陈旧消费为
0，并保留 pin 的合作身份写推迟。这个判定不是修复声明，也不表示 v0.4 或生产
环境安全。

### H27a — SUPPORTED

四条无 pin 对照复现了 U2 重验和 TOCTOU 边界。尤其
`no_pin_u2_auth` 的 H1 stale=0、wrong-at-U=4，说明消费点权威重验可以阻断
陈旧效果，却不能倒推消除 U 点已经发生的错误交付。所有八条路径在 X01 都有
stale=3：撤销发生在 U2 决定之后、效果之前，因此不在本次重验窗口内。

### H27b — SUPPORTED

每条 pin 路径的 H1 都保留 deferred_writes=2、hold_steps=18。
`pin_visible` 和 `pin_u2_visible` 的 H1 仍分别有 wrong-at-U=4，所以仅依赖
可见撤销状态不足，U 点必须采用权威状态或冻结模型定义的完整屏障。X03 的不合作
rebind 绕过推迟，留下每条 pin 路径 refs_leak 逐切点最大 1、
release_rejected 合计 3。

### H27c — SUPPORTED

`pin_revalidate_u2_auth` 与 `pin_revalidate_u2_barrier` 各自 18 个 H1 单元
均为 wrong-at-U=0、stale=0，同时 deferred=2、hold=18。代价也按预注册口径
保留：X04 的 U2 不可用产生 false_reject=3；X03 的 refs_leak 逐切点最大 1、
release_rejected 合计 3、false_reject 合计 3；barrier 路径在 X05 有
`u2_wait_steps=6`（3 cut × K=2）+ `u2_timeout=3`（wait+timeout 合计 9）、
`false_reject=3`。auth 路径阻断 X06（blocked=3），barrier 路径却在 X06
stale=3，并有 post_u_wrong=1。

以上修正是评审后的计数口径澄清，不改变预注册期望、判据或归档。

### H27d — SUPPORTED（边界仍存在）

X01 的 U2→effect TOCTOU 在全部路径均保持 stale=3。X06 的不合作撤销不进入
可见队列：auth 重验能看到权威位并阻断，visible/barrier 则会漏过。本结果只证明
冻结状态机内的组合性质，不证明现实中的并发时序、进程/线程同步、崩溃恢复、
网络、多主机或恶意写入者行为。

## 全量结果

矩阵为 8 路径 × 12 场景 × 3 切点，共 288 行。全表合计如下：

| 指标 | 合计 |
| --- | ---: |
| wrong_delivery_at_U | 20 |
| consumed_stale | 80 |
| effect_after_revocation | 68 |
| false_reject | 33 |
| revalidation_blocked | 35 |
| refs_leak | 12 |
| release_rejected | 12 |
| deferred_writes | 8 |
| hold_steps | 144 |
| u2_wait_steps | 8 |
| u2_timeout | 4 |
| post_u_wrong | 16 |

路径边界摘要：no_pin 的 H1 wrong/stale=4/7；no_pin_auth_u=0/3；
no_pin_u2_visible=4/6；no_pin_u2_auth=4/0；pin_visible=4/7；
pin_u2_visible=4/6；两个 pin_revalidate 组合路径均为 0/0。X01 在每条路径
stale=3。X03 对 pin 路径暴露条件释放的身份保护边界。X04 把不可用明确记为
拒绝而不是成功。X05 量出完整屏障等待上限的成本。X06 保留不合作绕队反例。

## 模型、归档与复现

实验是确定性、单进程、整数步模型，使用 Python 标准库 `sqlite3`、真实表、
事务、WAL 和读取快照。K=2 是冻结的屏障等待上限。它不是线程、进程、网络或
故障恢复实验；不得把这些计数外推为延迟、吞吐、概率或生产安全保证。

归档 `benchmark/pin-revalidate-results.jsonl` 有 288 行、234752 bytes；
SHA-256 为
`05e976e9a8d7fb5fc8cda656a7312cde9d723c121b4c21bbac8f4bfcad24c5d3`。
每行是排序键、紧凑 JSON。复现：

```sh
work=$(mktemp -d)
python3 -m benchmark.pin_revalidate_capture "$work/rows"
cmp "$work/rows" benchmark/pin-revalidate-results.jsonl
/usr/bin/python3 -m unittest -v test_pin_revalidate
```

协议和完整独立 oracle 见 `benchmark/pin-revalidate-plan.md`。任何单元与冻结
14 元组不同都应报告 COUNTEREXAMPLE，不得修改期望来适配实现；归档缺失、运行
不完整或无法确认签名时应报告 INDETERMINATE。

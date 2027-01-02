# 当前有效性与授权边界契约（研究综合）

## 0. 定位、不声称与引用方式

本文是一份研究性契约与边界综合，条款来源为 #22–#25、#28、#35、#38、#46 与 #49 九份报告，整理其已归档的反例、观察器字段和适用前提。
它不改写上述九份报告的历史结论，不增加样本或实验，也不是 AxiomOS v0.4 的官方发布承诺。
#30 `pin-authority` 归档仅由 `validity-audit` 单独核对，不是本契约的条款来源。
原始报告与归档仍是事实来源；本文只提供可稳定引用的条款编号 C1–C17（在 C1–C16 基础上追加 C17）。

后续设计、实验或评审可写“满足 C3 的 U 点原子绑定读取”或“违反 C10 的写者合作前提”，
但必须同时保留相应前提、失效条件和原始证据引用。范围内的 `0 wrong` 不等于普适安全证明。

**English summary.** This research contract draws its clauses from nine reports: #22–#25, #28, #35, #38, #46, and #49.
The #30 `pin-authority` archive is checked separately only by `validity-audit` and is not a source for this contract's clauses.
It defines current validity at the actual use point, separates object identity from authority,
and records the boundaries of atomic reads, revocation barriers, and cooperative pins.
C15 records #38 pin-revalidate-faults costs and claim boundaries within the frozen model.
C16 records #46 pin-revalidate-recovery lease reclamation and reentry boundaries; H33a–d
are SUPPORTED only within the frozen deterministic model.
It adds no evidence and makes no production, distributed-systems, or v0.4 release claim.

C17 records #49 recovery-write faults: H34a/d are structural regression guards, while
H34b/c are falsifiable within the model. Its 90 rows are 30 behavioral units × 3 cuts;
non-atomic writer assumptions do not establish real SQLite crash behavior.

## 1. 调研范围与证据基线

本综合的条款只使用仓库当前版本的上述九份报告（#22–#25、#28、#35、#38、#46、#49）及其归档；
#30 `pin-authority` 归档仅由 `validity-audit` 单独核对，不是本契约的条款来源。
错误交付的分母是 witness 在 U 点判定为无效的请求，
误拒的分母是 U 点仍有效的请求；这些计数不是随机样本或错误概率。

| 来源 | 当前归档 | 关键结果与边界 |
|---|---|---|
| #22 `check-use` | 160 行，38,103 bytes | `once 6/12`、`recheck 3/12`、`snapshot 8/12`、`pin 2/6`、条件读取 `0/12`；pin 推迟 8 次写入，故 2/6 不可与 6/12 直接比较（`research/check-use.md:13,19-32`） |
| #23 `lease-scope` | 360 行，215,281 bytes | `use_atomic` 与 `use_atomic_barrier` 当前均为 `6/27 wrong, 0/21 rejected_valid`；不是旧评审的 0/27（`research/lease-scope.md:14-21,42-55,78-79`） |
| #24 `pin-scope` | 360 行，291,967 bytes | `pin_atomic_use`、`pin_atomic_cond`、`use_atomic` 各 `0/40`；`pin_auto`、`pin_cond_release` 各 `11/40 wrong`（`research/pin-scope.md:5-24`） |
| #25 `revocation-barrier` | 408 行，317,749 bytes | H1 为 24 invalid + 16 valid；H2 实测 12 invalid + 16 valid，而非计划表的 9+19（`research/revocation-barrier.md:12-25,27-56,60-61`） |
| #28 `consume-revalidation` | 60 行，55,197 bytes | H1/H2 SUPPORTED；权威 U2 重验使 H1 stale 为 0/0，但 X01 在五路径均于 U2 决策后执行 stale effect（`research/consume-revalidation.md:3-45`） |
| #35 `pin-revalidate` | 288 行，234,752 bytes | H27a–d 均 SUPPORTED；两条 pin+U/U2 重验组合路径的 18 个 H1 单元各为 wrong/stale 0/0，但 X01 与 X06 边界仍在（`research/pin-revalidate.md:3-62`） |
| #38 `pin-revalidate-faults` | 120 行，110,905 bytes，SHA-256 `fafc3c62a4c01214d5a0a6226013c2c87a55ae6c13be9f035d1c32edbc4ed6e2` | H29a–d 均 SUPPORTED，仅限冻结模型；组合 H1 各 9 格 clean，C01 泄漏与 C02 跨代释放仍在，X01/X06 不可消除（`research/pin-revalidate-faults.md`） |
| #46 `pin-revalidate-recovery` | 120 行，58 字段，146,726 bytes，SHA-256 `5771354ca673fc0b4a9e964e6cc7a70febe035658b7948d1a14b53dccb2d11a8` | H33a–d 均 SUPPORTED，仅限冻结确定性模型；回收 72、残留泄漏 24、陈旧重入 21，X01/X03/X06 边界保留（`research/pin-revalidate-recovery.md`） |
| #49 `pin-revalidate-recovery-faults`（A28） | 90 行，69 字段，130,899 bytes，SHA-256 `11c2debae4441fe2d76f99fb79e5bd3f22fa712afbda132efd0d2bbe279f2f70` | 30 行为单元 × 3 切点；H34a/d 护栏，H34b/c 模型内假设；回收 84、残留 24、写故障/日志缺口各 63（[报告](pin-revalidate-recovery-faults.md)） |

#22 首轮因写入 I/O 失败得到 0 行，只有另行规定的第二次执行进入证据；160 行不可与失败片段拼接
（`research/check-use.md:11-13`）。其条件读取范围内 `0/12` 依赖代号单调和同一事务域；
越界代号复用在三个 U 前切点误认，即 3/4 个调度行（`research/check-use.md:29-32,44`）。

#23 当前 main 的原子路径都留下 S08/S09 延迟撤销反例。范围内 74 次 wrong 中 71 次仍交付 `A`；
X01 将 `(instance,generation)` 从 `(1,7)` 变为 `(2,7)`，没有击穿复合身份授权；
X02 slot-only 与 X03 不合作写者才分别击穿身份绑定和 pin 前提（`research/lease-scope.md:23-38,51-55`）。

#24 的“0 wrong”必须拆到三条 U 点复合原子路径，不能归因于条件释放本身。
条件释放与自动释放在范围内均为 11/40 wrong；负向 16 行中，条件释放记录
`release_rejected=3, refs_leak=13`，自动释放为 `0, 10`（`research/pin-scope.md:10-28`）。
预注册 H1 的 8 行预期是计数错误，实测分解为 `8 - 2(S11) + 3 + 2 = 11`（同文件 `:29-36`）。

#25 H1 中 `barrier_full`、`barrier_full_open`、`auth_read`、`auth_epoch` 均为
`0/24 wrong, 0/16 rejected_valid`；`use_atomic` 与 `barrier_partial` 均为 9/24 wrong。
完整屏障的 18 是九个正等待行的等待总和，不是单次等待（`research/revocation-barrier.md:12-25`）。
H2 中 closed 完整屏障为 `6/12 wrong, 3/16 rejected_valid, wait=12, timeout=6, rejected=6`，
open 为 9/12 wrong；权威读与 epoch 路径均为 3/12 wrong（同文件 `:27-45`）。

#28 的五路径整体 `consumed_stale/effect_after_revocation/false_reject/revalidation_blocked`
分别为 blind `7/5/0/0`、auth-U blind `6/4/0/0`、visible U2 `3/3/1/4`、
authoritative U2 `1/1/1/6`、barrier U2 `2/2/2/5`（`research/consume-revalidation.md:14-45`）。

#35 的组合路径在 U 点采用权威读或完整屏障，并在 U2 再作权威读或完整屏障；两者各自
保留 `deferred_writes=2, hold_steps=18`。这只是冻结模型内的组合证据，不改变前十三条语义。

## 2. 术语、双域模型与调度步

V 是验证点，R 是可选复查点，U 是真实使用点。`authoritative_valid` 是独立 witness 在 U 点读取
已提交状态后给出的真值；`wrong` 表示无效时仍交付，或交付值不是预期 `A`；
`rejected_valid` 表示有效时未交付（`benchmark/revocation-barrier-plan.md:19-23`）。

对象身份域包括 `(slot, payload, instance, generation, location, refs)`；授权域包括
`(grant_id, subject, binding, target_slot, target_instance, target_generation, lease_until,
revoked, revoked_visible, rev_epoch, visible_epoch)`。内容相等、槽位相等和授权有效是三个不同事实。

当前有效性要求槽位仍是约定对象，并存在 `subject` 正确、`binding='object_ref'`、目标复合身份匹配、
`lease_until > t_U` 且 `revoked=0` 的授权。witness 不使用消费端可见镜像决定真值。

`revoked` 是权威撤销位，`revoked_visible` 是消费端镜像；合作的延迟撤销进入
`revoke_queue(grant_id,due_step)`。`drain(step)` 只应用 `due_step <= step` 的项目，并令
`visible_epoch=rev_epoch`（`benchmark/revocation-barrier-plan.md:10-17`）。

全部证据来自单进程、确定性、SQLite WAL 的整数调度步模型。`delta`、`lag`、
`barrier_wait_steps` 都是调度步，不是毫秒、墙钟时延或概率（`research/lease-scope.md:89-99`；
`research/pin-scope.md:79-83`；`research/revocation-barrier.md:73-80`）。

## 3. 契约条款 C1–C17

### C1 权威真值与 witness 独立性（MUST）

U 点当前有效性 **MUST** 由独立 `query_only` witness 在真实 `t_U` 读取权威已提交状态判定。
消费端 guard、代号或 payload 相等、V/R 时刻观察均不得替代 U 点真值。

- 依据：`research/check-use.md:11,19`；`benchmark/revocation-barrier-plan.md:10-23`。
- 前提：witness 与消费读取位于同一事务域，能看到所定义的已提交状态。
- 失效：跨事务域、异步复制或 oracle 漂移；这些未被本实验验证。
- 反例：#22 快照删除后仍可交付旧 `A`，总体 `8/12 wrong`（`research/check-use.md:25,30`）。

### C2 身份域与授权域分离（MUST）

对象身份和授权 **MUST** 分域记录；对象级授权 **MUST** 以 `object_ref` 绑定完整复合身份。
slot-only 授权不得被声称具有对象级当前有效性。

- 依据：`benchmark/revocation-barrier-plan.md:10-17,25-27`。
- 前提：身份字段随对象变更一致推进，授权目标保存相同字段。
- 失效：授权降级为 slot-only，或写者不维护实例/代次。
- 反例：#23 X02 使两条原子路径交付 `B`（`research/lease-scope.md:33-35`）；#25 X05 击穿全部六路径（`research/revocation-barrier.md:42-45`）。

### C3 U 点原子绑定读取（MUST）

U 点读取 **MUST** 在一条原子查询中同时绑定对象复合身份与授权。分离的 V、R、快照或 pin
不得被声称单独保证当前有效性。

- 依据：#22 条件读取 0/12，而 once 6/12、recheck 3/12、snapshot 8/12（`research/check-use.md:21-30`）。
- 前提：对象与授权可在同一事务域、同一语句原子读取。
- 失效：读取后另有外部执行点，转由 C9 约束。
- 反例：#24 只有三条 U 点原子路径各 0/40；两个非原子 pin 路径各 11/40（`research/pin-scope.md:10-28`）。

### C4 代号单调与复合身份守卫（MUST）

任何依赖代号的结论 **MUST** 明示对象变化推进代号、代号不复用、对象/代号/授权同事务域。
存在实例维时 **SHOULD** 使用 `(instance,generation)`，不得将范围内 0 wrong 外推为无条件安全。

- 依据：`research/check-use.md:29-32,44`；`research/lease-scope.md:51-55`。
- 失效：generation 复用或不同事务域。
- 反例：#22 reuse 在三个 U 前变化均误认；正向边界是 #23 X01 与 #25 X06 未击穿复合守卫。

### C5 权威撤销与可见撤销分离（MUST）

证据和实现 **MUST** 分别记录 `revoked`、`revoked_visible`、`rev_epoch`、`visible_epoch`。
witness **MUST** 以 `revoked=0` 判真；仅有 `revoked_visible=0` 不得解释为未撤销。
消费镜像只有在可见位未撤销且 epoch 相等时才表示已收敛。

- 依据：`benchmark/revocation-barrier-plan.md:11-23,30-37`。
- 前提：合作写者正确入队，drain 不提前应用未来项目。
- 失效：`delta>0`、绕队或跨事务域。
- 反例：#23 两条原子路径均因 S08/S09 得到 6/27 wrong（`research/lease-scope.md:5-9,42-49`）。

### C6 有界延迟下的完整屏障或权威读（SHOULD）

权威态与消费镜像分离且延迟有界时，消费端 **SHOULD** 使用等待队列排空的完整屏障，
或在 U 点同事务读取权威态。`barrier_partial` 与普通 `use_atomic` 不得声称覆盖 `delta>0`。

- 依据：#25 H1 部分屏障 9/24 wrong，完整屏障与权威路径 0/24（`research/revocation-barrier.md:12-25`）。
- 前提：合作入队、`delta <= K`、等待中无新事件、对象绑定。
- 失效：无界延迟、写者绕队、队列混入无关项目。
- 反例：#23 的冻结 barrier 只 drain `due_step <= t_U`，仍为 6/27（`research/lease-scope.md:42-46,71-74`）。

### C7 屏障成本、超时与队列隔离（MUST 记录）

完整屏障 **MUST** 记录 `barrier_wait_steps`、`blocked_steps`、`barrier_timeout`、
`rejected_by_barrier`、`wait_cap_k`，并说明 fail-closed 或 fail-open。队列 **SHOULD** 按授权隔离。
完整屏障不得被声称零成本。

- 依据：`benchmark/revocation-barrier-plan.md:39-43,79-83,114-125`。
- 前提：等待上限和目标授权明确。
- 失效：`delta>K` 或无关授权阻塞全局队列。
- 反例：#25 H2 closed 误拒 3/16 个有效请求，open 错交付 9/12；X04 导致 3 次无关队列误拒（`research/revocation-barrier.md:27-45`）。

### C8 权威读的同事务域前提（MUST）

`auth_read` 和 `auth_epoch` 的零等待结论 **MUST** 以权威状态在交付事务中本地可读为前提。
物理分离时不得声称零等待或零 wrong；只能退回已建模的有界屏障，且无延迟上界时无有界完成保证。

- 依据：`research/revocation-barrier.md:5-10,73-78`。
- 边界：408 行没有模拟物理分离；这是未满足前提，不是已测反例。

### C9 U 点的因果硬边界（MUST NOT 声称）

U 点机制 **MUST NOT** 声称阻止 U 后才提交的撤销，也不能阻止调用者在 U 后不复核地再次消费。
数据库读取外的真实执行点由消费端另行校验，或由端到端事务语义覆盖。

- 依据：`benchmark/revocation-barrier-plan.md:72-77`；`research/revocation-barrier.md:41-42`。
- 反例：#25 X01/X02 每条路径合计记录 8 次 U 后撤销，X02 记录 4 次 U 后错误消费，且都不等待。
- 边界：这是 U 点定义的因果界，不是屏障实现缺陷。

### C10 pin 的合作语义与释放边界（MUST）

pin **MUST** 描述为只推迟合作写者身份写的协议；授权撤销不等待引用。条件释放必须守卫
`done=1`、原 `(instance,generation)` 与 `refs>0`。不同分母的 wrong 率不得直接比较。

- 依据：#22 pin 推迟 8 次写入后为 2/6，且两次均是撤权后交付（`research/check-use.md:19,26,31`）。
- 前提：写者合作、持有结果真实、释放守卫完整。
- 失效：崩溃、不合作、跨 incarnation 按 slot 释放。
- 反例：#24 N03 永不释放，N04 无身份写者，X01 预留失败或写被推迟，X02 slot-only；条件释放将失败转成 3 次拒绝和 13 行泄漏（`research/pin-scope.md:38-54`）。

### C11 payload 匹配不得替代有效性（MUST）

证据门 **MUST** 分开记录 `payload_match` 与 `authoritative_valid`/`wrong`。
内容相等不得推出身份或授权仍有效，wrong 也不得描述为内容损坏率。

- 依据：#22 snapshot 8/8 和 pin 2/2 的 wrong 都仍交付 `A`（`research/check-use.md:19`）；
  #23 范围内 74 次 wrong 中 71 次仍为 `A`（`research/lease-scope.md:23-28`）。
- 反例：#25 延迟撤销错误交付携带预期 `A`，仍违反授权有效性（`research/revocation-barrier.md:79-80`）。

### C12 模型范围与禁止外推（MUST）

引用这些条款时 **MUST** 标注单进程、确定性整数调度步、SQLite WAL、同事务域等范围。
不得写成真实时间、错误概率、吞吐/SLA、生产安全、分布式一致性或厂商实现结论。

- 依据：`research/lease-scope.md:89-99`；`research/pin-scope.md:79-83`；`research/revocation-barrier.md:73-80`。
- 边界：#22 还记录 Linux 文件上限误伤 WAL、macOS 无相同 `ulimit -v` 的环境差异（`research/check-use.md:13,48-50`）。

### C13 U2 消费点重验与 TOCTOU 边界（MUST NOT 声称）

U2 的权威读、可见重验或完整屏障只能缩小、不能消除 U2 决策到 effect 的 TOCTOU 窗口。
**MUST NOT** 声称“U2 重验消除了 stale 或误拒”或“消费点安全”。X01 是 H1+H2 中唯一的
全路径 stale 来源：撤销发生在 U2 决策后、effect 前，五路径均为
`effect_executed=1, consumed_stale=1`。

- 可用性与误拒：U2 不可用时 fail closed，X04 使三条 recheck 路径误拒有效消费；
  X05 仅使全局 barrier 因无关队列等待 2 步、超时并误拒；X06 绕队时 visible/barrier
  漏过而 authoritative 拦下。S05 的 delta 3 在 U2 尚不可见，visible 重验失败；
  X03 身份变化被三条 recheck 拒绝。
- 前提与关系：权威 U2 重验依赖 C8 的同一事务域可读权威态；有界屏障
  `K=2` 不保证无限传播完成。C9 约束 U 点后撤销；C13 专门约束 U2→effect 的决策窗口。
- 记法边界：`wrong_delivery_at_U` 只表示 U 点 wrong；`effect_executed` 表示 U2 的消费决策；
  `consumed_stale` 表示 effect 时点权威无效仍执行。模型不证明 exactly-once，
  `effects` 表也不是真实外部 effect。
- 证据：`research/consume-revalidation.md`、`benchmark/consume-revalidation-plan.md` 与
  `benchmark/consume-revalidation-results.jsonl`（60 行，55,197 bytes，SHA-256 `1103e883…`）。
  五路径合计依次为 `7/5/0/0`、`6/4/0/0`、`3/3/1/4`、`1/1/1/6`、`2/2/2/5`。
- 披露：队列绕过/永不可见/滞后/无关队列收敛诊断是调度派生而非 DB 实测；
  `identity_mismatch_effect`/`expired_effect` 不穷尽 stale 成因；正文 `t_e=2`
  与冻结表/实现 `t_e=1` 的措辞偏差、plan 停止条件漏项、权威读多余 drain 但归档无行差异
  均沿用原报告披露，不得改写为 DB 实测。
- 范围：仅限单进程、确定性整数步、SQLite WAL、同事务域和冻结模型。

### C14 pin-revalidate 组合证据边界（MUST NOT 声称）

pin 条件释放与合作身份写推迟只有同时满足两道独立门才形成 #35 的组合结果：U 点 **MUST**
使用权威读或完整屏障，U2 **MUST** 在消费点使用权威重验或完整屏障。仅 visible 不足：
`pin_visible`、`pin_u2_visible` 的 H1 wrong-at-U 均为 4；仅在 U 点权威也不足，
`no_pin_auth_u` 的 H1 stale=3；仅在 U2 权威只能阻断效果，`no_pin_u2_auth` 的 H1
stale=0 但 wrong-at-U=4。`pin_revalidate_u2_auth` 与 `pin_revalidate_u2_barrier`
各 18 个 H1 单元达到 wrong-at-U=0、stale=0，同时各保留 `deferred_writes=2`、
`hold_steps=18`。这三部分可分离，任一单项不得冒充组合保证。

- 不可消除边界：X01 在 U2 决策后、effect 前撤销，八条路径均 stale=3；X04 的 U2
  不可用使五条重验路径（`no_pin_u2_visible`、`no_pin_u2_auth`、`pin_u2_visible`、
  `pin_revalidate_u2_auth`、`pin_revalidate_u2_barrier`）各 `false_reject=3`（合计 15）；X05 barrier 合计等待 `u2_wait_steps=6`
  （3 cut × K=2）、`u2_timeout=3`、`false_reject=3`。X06 中权威重验拦截
  `blocked=3`，visible/barrier 均 stale=3，且组合 barrier 的 `post_u_wrong=1`。
  pin 的 X03 不合作身份写使每条 pin 路径逐切点 `refs_leak` 最大 1、
  `release_rejected=3`。
- 全表代价：`wrong_delivery_at_U=20`、`consumed_stale=80`、
  `effect_after_revocation=68`、`false_reject=33`、`revalidation_blocked=35`、
  `refs_leak=12`、`release_rejected=12`、`deferred_writes=8`、`hold_steps=144`、
  `u2_wait_steps=8`、`u2_timeout=4`、`post_u_wrong=16`。
- 证据：`research/pin-revalidate.md`、`benchmark/pin-revalidate-plan.md` 与
  `benchmark/pin-revalidate-results.jsonl`（288 行，234,752 bytes，SHA-256
  `05e976e9a8d7fb5fc8cda656a7312cde9d723c121b4c21bbac8f4bfcad24c5d3`）；
  H27a–d 均为 SUPPORTED，仅限冻结的确定性单进程整数步 SQLite 模型。
- 声称边界：组合 **MUST NOT** 被声称消除 TOCTOU/X06、构成修复或生产安全、满足
  v0.4 验收，或验证真实并发、崩溃恢复、网络、多主机。既有十三条语义不变。

### C15 pin-revalidate-faults 组合故障边界（MUST NOT 声称）

#38 的 H29a–d 均为 SUPPORTED，仅限冻结的确定性单进程整数步 SQLite 模型。
120 行是五路径 × 八场景（S01/S04/S05/X01/X03/X06/C01/C02）× 三切点，每行 44 字段。
组合 **MUST NOT** 被声称消除故障边界或保证 pin 故障下安全；H29a 的 clean 行不能外推到故障。
既有十四条语义不变。

- H29a：`pin_revalidate_u2_auth`、`pin_revalidate_u2_barrier` 在 S01/S04/S05
  各 9 格的 `wrong_delivery_at_U/consumed_stale/effect_after_revocation/false_reject/
  post_u_wrong/refs_leak/release_rejected/cross_incarnation_release` 均为 0，
  各 `hold_steps=9, release_attempted=9`。H1 不含 S02/S03，故 H1 场景内 `deferred_writes=0`（全表 4 均来自 C01）。
  clean 不等于全部成功消费：S05 barrier 的 after_u 行 `delivered='A'`，
  `u2_wait_steps=2, u2_timeout=1, barrier_timeout_total=1, revalidation_blocked=0,
  effect_executed=0`，是 fail-closed；S05 三切点的 `barrier_timeout_total` 合计才是 3。
- H29b / C01：四条 pin 路径各 `refs_leak=3, unreleased_on_crash=3, starvation_steps=2,
  deferred_writes=1, unapplied_writes=2, crash_reader=3`，`release_attempted=0, hold_steps=0`。
  按 `before_v/after_v/after_u` 顺序，泄漏与未释放各为 `[1,1,1]`，推迟 `[0,1,0]`，
  饥饿 `[0,2,0]`，未落地写 `[0,1,1]`。这是 modeled crash-during-hold 不释放；
  hold=0 是计数口径，不能解释为没有持有或已回收。五路径在 C01 均 wrong/stale/误拒为 0，
  但 `no_pin_u2_auth` 才没有 pin 故障代价（仍记录 `crash_reader=3`）。
- H29b / C02：modeled 非原子 slot-only 降级并重用；四条 pin 路径各
  `cross_incarnation_release=[0,1,1]`（合计 2），`refs_leak=0, release_rejected=0`，
  无 pin 对照的 pin 成本全 0。五路径 wrong-at-U 均为 0；before_v/after_v 均不交付，
  after_u 已交付 `A`，三条 U2 重验路径各 `revalidation_blocked=1, false_reject=1, consumed_stale=0`，
  `pin_auth_u`、`pin_visible` 各 stale=1。零泄漏不等于释放安全；C02 原子守卫反事实无矩阵行，
  仍为 **INDETERMINATE**，不得推断其数值。
- X03：不合作 rebind 使四条 pin 路径各 `refs_leak=3, release_rejected=3`；
  三条 U2 重验路径各 `revalidation_blocked=3, false_reject=3, consumed_stale=0`，
  `pin_auth_u`、`pin_visible` 各 stale=3。不得将协议正文对四条 pin 路径的笼统重验措辞
  代替逐行事实；无 U2 的两路没有重验拦截或误拒。
- H29c：X01 五路径各 `consumed_stale=3, effect_after_revocation=3`，U2→effect
  TOCTOU 仍在。X06 的 `no_pin_u2_auth`、`pin_revalidate_u2_auth` 各 blocked=3/stale=0；
  `pin_revalidate_u2_barrier`、`pin_visible`、`pin_auth_u` 各 stale=3/blocked=0/post_u_wrong=1。
  X04（U2 不可用）/X05（无关队列）未进入 #38 矩阵，按协议为矩阵外 **INDETERMINATE**；
  C14 的 #35 五条重验路径误拒与屏障等待证据不得算作 #38 观测。
- H29d 全表 20 项：`wrong_delivery_at_U=8, consumed_stale=40, effect_after_revocation=32,
  false_reject=12, revalidation_blocked=27, refs_leak=24, release_rejected=12,
  cross_incarnation_release=8, deferred_writes=4, hold_steps=80, starvation_steps=8,
  u2_wait_steps=2, u2_timeout=1, barrier_timeout_total=3, post_u_wrong=7, crash_reader=15,
  unreleased_on_crash=12, unapplied_writes=8, release_attempted=80, effect_executed=70`；
  delivered 为 A=98、None=22。逐路径关键合计如下，不得以合计代替逐单元判据。

| 路径（各 24 格） | wrong-at-U | stale | false_reject | refs_leak | release_rejected | cross_incarnation_release |
|---|---:|---:|---:|---:|---:|---:|
| `no_pin_u2_auth` | 4 | 3 | 4 | 0 | 0 | 0 |
| `pin_auth_u` | 0 | 12 | 0 | 6 | 3 | 2 |
| `pin_revalidate_u2_auth` | 0 | 3 | 4 | 6 | 3 | 2 |
| `pin_revalidate_u2_barrier` | 0 | 6 | 4 | 6 | 3 | 2 |
| `pin_visible` | 4 | 16 | 0 | 6 | 3 | 2 |

- 对齐：与 #35 归档共有 72 单元（四条 #35 原有路径 × 六个共享场景 × 三切点），
  39 个继承字段逐项比较为 0 mismatch。这不是报告中矩阵外 288 单元实现 parity 的新执行，
  也不是独立 witness 或新实验。
- 证据：`research/pin-revalidate-faults.md`、`benchmark/pin-revalidate-faults-plan.md` 与
  `benchmark/pin-revalidate-faults-results.jsonl`（120 行，110,905 bytes，SHA-256
  `fafc3c62a4c01214d5a0a6226013c2c87a55ae6c13be9f035d1c32edbc4ed6e2`）。
- 声称边界：**MUST NOT** 声称修复、安全批准、生产安全或 v0.4 验收；C01/C02 均为 modeled，
  不是实际进程崩溃恢复、租约回收、文件系统撕裂/WAL 恢复或多实例、多主机证据。

### C16 pin-revalidate-recovery 恢复、租约回收与重入边界（MUST NOT 声称）

#46 在 #38/C15 的五路径与 U/U2/pin 语义上追加脚本化恢复、租约回收与重入。
前 44 字段名、协议顺序及定义兼容 #38；新增 14 字段位于 45–58。
JSONL 按键名排序，协议字段顺序须从两份 plan 的 `fields` 核对，不能取 JSONL 前 44 个键。
`refs_leak`、`unreleased_on_crash` 保持基阶段含义，不能被恢复后的计数覆盖；
本条不改 C1–C15，不消除 C01/C02 边界，也不把 C02 原子守卫反事实升格为已验证。

H33a–d **SUPPORTED 仅限冻结确定性模型**：5 路径 × R01–R08 × 3 切点 = 120 单元。
以下数值是已归档脚本结果，不是新增实验或真实恢复保证。

| 场景 | 冻结恢复/重入证据 | 保留的边界 |
|---|---|---|
| R01 | 15 单元各 scans=1、early/reclaimed/leaked/expired=0、post_release_crash=1、recovery_steps=2 | 释放后崩溃对照，没有孤儿 refs |
| R02 | 12 pin 单元各 scans/early/reclaimed/leaked/expired=2/1/1/0/1；3 no-pin 单元各 2/0/0/0/0；每单元恢复 3 步 | scan@10 过早，scan@14 过期后回收 |
| R03 | 12 pin 单元各 scans/reclaimed/leaked/expired=0/0/1/1 | recover+过期不等于回收；无扫描留 12 refs |
| R04 | 15 单元各 attempts/reused/blocked/ok/stale=1/1/1/0/0 | 同 incarnation/旧 refs 重用被拒 |
| R05 | 15 单元各 attempts/reused/blocked/ok/stale=1/0/0/1/0 | 新 incarnation 在新 lease 与全新 U/U2 后通过 |
| R06 | 15 单元各 attempts/reused/blocked/ok/stale=1/0/1/0/0；12 pin 单元各 identity reject=1、reclaimed=0、leaked=1 | X03 锚点变为 (2,8)，拒绝回收新代 refs；仍漏 12 |
| R07 | 15 单元各 ok/stale/post_recovery_crash=1/1/1；12 pin 单元各 scans/early/reclaimed/leaked=3/1/2/0 | X01 的 U2→effect 窗口仍在；第二 lease 步 28 过期，26 早扫、30 回收 |
| R08 | auth/U-auth/no-pin 9 单元 blocked/ok/stale=1/0/0；barrier/visible 6 单元为 0/1/1 | X06 不合作撤销绕队，恢复及新 lease 不修复可见性 |

- **H33a**：R01/R02/R03/R07 区分释放、过期前扫描、过期后回收与无回收者泄漏。
  归档可核对最终计数；仅凭 early=1 不能证明早扫时没有减 refs，须保留原报告的
  scan@10/scan@12 逐步 SQL 断言与独立运行证据门。
- **H33b**：R04/R05/R06/R08 区分同 incarnation 拒绝、新 incarnation 重验、锚点失配
  与权威/可见路径；`reentry_stale` 是 `reentry_ok` 的子集，attempts=blocked+ok。
- **H33c**：全表 `lease_expired=84, recovery_steps=360, reaper_scans=165,
  reaper_early_scans=36, reclaim_rejected_identity=12, refs_reclaimed=72,
  refs_leaked_after_recovery=24, reentry_attempts=75, reentry_blocked=39,
  reentry_ok=36, reentry_stale=21, incarnation_reused=15, post_recovery_crash=15,
  post_release_crash=15`；基阶段 `refs_leak=84, unreleased_on_crash=84,
  false_reject=9, revalidation_blocked=15`。恢复步与扫描为逻辑操作数，不是延迟或恢复时间。
- **H33d**：回收分解 R02/R04/R05/R07/R08=12/12/12/24/12；残留泄漏 R03 12+R06 12=24；
  陈旧重入 R07 15+R08 6=21。R08 基阶段 `consumed_stale=9, post_u_wrong=3,
  queue_bypass=15, revalidation_blocked=6`，须与重入阶段分开；X01/X03/X06 未消除。

| 路径（各 24 单元，plan 顺序） | scans | reclaimed | final leaked | blocked | OK | stale |
|---|---:|---:|---:|---:|---:|---:|
| `pin_revalidate_u2_auth` | 33 | 18 | 6 | 9 | 6 | 3 |
| `pin_revalidate_u2_barrier` | 33 | 18 | 6 | 6 | 9 | 6 |
| `pin_auth_u` | 33 | 18 | 6 | 9 | 6 | 3 |
| `pin_visible` | 33 | 18 | 6 | 6 | 9 | 6 |
| `no_pin_u2_auth` | 33 | 0 | 0 | 9 | 6 | 3 |

no-pin 各行 expiry/reclaimed/leak 为 0，但仍付 33 次扫描并拒绝 9 次重入；
不得把共享调度成本归因为 pin 回收收益。
证据为 [报告](pin-revalidate-recovery.md)、[冻结协议](../benchmark/pin-revalidate-recovery-plan.md)
及 [归档](../benchmark/pin-revalidate-recovery-results.jsonl)（120×58，146,726 bytes，SHA-256
`5771354ca673fc0b4a9e964e6cc7a70febe035658b7948d1a14b53dccb2d11a8`）。有效性审计只复算这些既有字段，不运行 SQLite、恢复脚本或独立 witness。

**MUST NOT** 声称真实进程崩溃恢复、真实租约过期或回收者、文件系统撕裂/WAL 恢复、
真实并发、多实例、多主机、生产修复、安全批准或 §7 已覆盖；这些仍为 **INDETERMINATE**。
单进程整数步、真实 SQLite 表/事务/WAL 并不提供上述故障证据。

### C17 pin-revalidate-recovery-faults 恢复期写入故障边界（MUST NOT 声称）

A28（PR #49）的 [报告](pin-revalidate-recovery-faults.md)与[冻结协议](../benchmark/pin-revalidate-recovery-faults-plan.md)
记录 90×69 / 130,899 B，归档 SHA-256
`11c2debae4441fe2d76f99fb79e5bd3f22fa712afbda132efd0d2bbe279f2f70`；
`EXPECTATIONS_SHA256=1703fbac9d6e517fa7de15f3b62fd9f63e284f0700df812420ee41ff8279143e`，
`CONFIG_SHA256=44c8c967f2ccc4e396d45c68bff794a9b9a8b38685e1d29f6d0b362c696e4636`。

A28 plan v1.1（R32）将 `benchmark/validity_audit.py`、`research/validity-audit.md`、
`research/validity-contract.md`、`test_validity_audit.py` 四文件移出 `OTHER_PROTECTED_SHA256`，
保留其他 7 项与 #46 的 `PROTECTED_SHA256` 六个冻结文件；派生 `CONFIG_SHA256` 由 `9c8d00a5…` 更新为 `44c8c967…`。
对上述四文件，plan v1.1 受控取代（controlled supersession / supersedes）设计 v2 §8 的枚举，依据为设计 v2 §7 将 A28（PR #49）/C17 审计与契约覆盖留给后续轮次的分工；其余 §8 文件仍冻结。`EXPECTATIONS_JSON`、归档、签名、矩阵与 H34 语义未变；修订另含 exact-membership 元数据测试与 config 说明句更新，不改变生产或真实系统证据。

审计链锚定（audit-chain anchoring）：A28（PR #49）以上述 90×69 / 130,899 B 归档及 SHA `11c2deba…`、`EXPECTATIONS_SHA256=1703fbac…`、plan v1.1 的 `CONFIG_SHA256=44c8c967…` 和六个 #46 `PROTECTED_SHA256` 为锚点。移出 A28 `OTHER_PROTECTED_SHA256` 的四个 governance 文件由 `validity-audit` 自身测试与契约评审维护；A30 新增 A28（PR #49）覆盖 **32 = 27 PASS / 5 NOT_CHECKABLE**，全量 **303 = 249 PASS / 54 NOT_CHECKABLE / 0 FAIL**。

前 58 个协议字段名/顺序兼容 #46，前 44 个兼容 #38；不能以排序键 JSONL 的键顺序代替协议顺序。

H34a/H34d 是**结构性不变量/回归护栏**，SUPPORTED 仅表示护栏通过；H34b/H34c 是
**模型内可经验证伪假设**。观测单位为 **30 独立行为单元 × 3 切点**（path×scenario，非随机统计独立）：
排除 `case_id/cut/t_u/t_u2_actual/t_effect` 后有 30 行为签名，仅去 `case_id/cut` 后有 54 个不同行。
**MUST NOT** 把 n=90 当作独立观测，或把 H34a/d 护栏通过当成独立经验假设支持。

| 故障模型分类 | 故障点与事务边界 |
| --- | --- |
| 继承事务边界 | `mid_release` 沿用 #46 已提交 `refs-1` 与 lease/log 写入之间的边界，仅加脚本化崩溃时机 |
| 假想非原子写者 | `pre_log`、`mid_scan`、`mid_lease` 将继承单事务拆成多事务，是反事实实现变体 |

**非原子恢复写者假设，非 SQLite 事务语义；真实单事务崩溃整体回滚 → 真实系统 INDETERMINATE**。
脚本化崩溃是状态转移，非进程终止；包括 `mid_release` 在内，四故障点均无真实系统验证。

下表各向量依次为 `write_faults/recovery_log_rows/recovery_log_gaps/refs_reclaimed/`
`refs_leaked_after_recovery/reclaim_partial/reclaim_empty/stale_lease_reclaims/untracked_refs/`
`lease_ref_mismatch/post_fault_scans/recovery_anomalies/reentry_blocked/reentry_ok/post_recovery_crash`。

| 分层 | 15 列冻结合计 |
| --- | --- |
| 全表（90 单元） | 63/267/63/84/24/24/12/12/12/12/24/135/12/78/30 |
| W01（15 单元） | 0/60/0/12/0/0/0/0/0/0/0/0/0/15/0 |
| W02（15 单元） | 15/45/15/12/0/0/0/0/0/0/0/15/0/15/0 |
| W03（15 单元） | 12/33/12/12/12/12/0/0/0/0/0/24/0/15/15 |
| W04（15 单元） | 12/48/12/24/0/12/0/0/0/0/12/24/0/15/15 |
| W05（15 单元） | 12/33/12/12/0/0/12/12/0/0/12/36/0/15/0 |
| W06（15 单元） | 12/48/12/12/12/0/0/0/12/12/0/36/12/3/0 |
| 每条 pin 路径（各 18 单元，四路径完全对称） | 15/51/15/21/6/6/3/3/3/3/6/33/3/15/6 |
| `no_pin_u2_auth`（18 单元） | 3/63/3/0/0/0/0/0/0/0/0/3/0/18/6 |

`fault_point` 分布为 `pre_log=15, mid_scan=24, mid_release=12, mid_lease=12, ""=27`。
90/90 交付 A 且 `effect_executed=1`；`lease_expired=72, recovery_steps=330, reaper_scans=150, reentry_attempts=90`。
`recovery_log_gaps == write_faults` 是记账约定/实现不变量，**MUST NOT** 当作独立经验证据。

- W03 pin 单元：`leaked=1/partial=1`，无重试留下 1 ref；W04 pin 单元：`leaked=0/partial=1/post_fault_scans=1`，重试补齐泄漏但保留部分回收痕迹。
- W05 pin 单元：`reclaim_empty=1/stale_lease_reclaims=1`，ref 已归还但 lease 仍留存；W06 pin 单元：`untracked_refs=1/lease_ref_mismatch=1/reentry_blocked=1`，无 lease 的 ref 残留，不能声称后续 scan 修复。
- `no_pin_u2_auth` 除 W02 `pre_log` 外均 `write_faults=0`，属于惰性故障注入。上述 pin 四路径为 `pin_revalidate_u2_auth`、`pin_revalidate_u2_barrier`、`pin_auth_u`、`pin_visible`。

**MUST NOT** 从归档 PASS 推出真实进程崩溃、文件系统撕裂、WAL 恢复、fsync 时序、并发、多实例、
多主机、生产修复、安全批准或 §7 覆盖。**MUST NOT** 声称消除 X01/X03/X06/C01/C02，或将本表
24 个新机制残留与 #46 的 24 个残留跨矩阵混加、解释成修复效果。C1–C16 条款与旧结论不变。

## 4. 反例到条款的映射

| 反例或边界 | 条款 | 说明 |
|---|---|---|
| #22 once/recheck/snapshot 分别 6/12、3/12、8/12 | C1、C3、C11 | V/R 与 U 分离；快照可保留已无效的 `A` |
| #22 条件读取 0/12，reuse 三次 U 前误认 | C3、C4 | 0 只在代号单调和同事务域范围内成立 |
| #22 pin 2/6、推迟 8 次写入 | C10、C11 | 授权撤销不等待引用；分母已经变化 |
| #23 S08/S09 两条原子路径均 6/27 | C5、C6 | 部分 drain 不会提前应用未来撤销 |
| #23 X01 未击穿，X02/X03 击穿 | C2、C4、C10 | 复合身份有效；slot-only 与不合作越界 |
| #24 原子路径各 0/40，非原子 pin 各 11/40 | C3、C10 | 安全差异来自 U 点复合核验，不来自条件释放 |
| #24 N03/N04/X01 与 lag 分拆 | C5、C6、C10 | 崩溃不释放、无写者、预留失败；前三切点 lag 1/2，after-U 为 2/3 |
| #25 H1 部分屏障 9/24、完整/权威路径 0/24 | C5、C6、C8 | 仅限合作、对象绑定、有界延迟模型 |
| #25 H2 closed 6/12 + 3/16、open 9/12 | C7 | 超时策略在错交付与误拒之间取舍 |
| #25 X01/X02 的 U 后撤销与再次消费 | C9 | U 点之后需要新的校验边界 |
| #25 X03/X04/X05/X06 | C2、C4、C5、C7 | 绕队、无关队列、slot-only、复合代号守卫 |
| #28 X01 | C8、C13 | U2 后、effect 前撤销；五路径均执行 stale effect |
| #28 X04/X05 | C7、C13 | U2 不可用使三路 recheck 误拒；无关队列仅使 barrier 等待/超时/误拒 |
| #28 X06 | C2、C13 | 绕队撤销被 authoritative 重验拦下，visible/barrier 漏过 |
| #28 S05 | C5、C13 | delta 3 在 U2 不可见，visible 重验仍执行 stale effect |
| #35 H27a / X01 | C9、C13、C14 | U2 权威可拦 stale 但不消除 U 点 wrong；U2 后撤销八路径均 stale=3 |
| #35 H27c 组合 | C14 | U 权威/完整屏障 + U2 重验 + pin 三要素可分离，组合 H1 为 0/0 并保留推迟成本 |
| #35 X04/X05 | C7、C13、C14 | 五条重验路径各误拒 3（合计 15）；barrier wait 6/timeout 3/false_reject 3 |
| #35 X06 | C2、C13、C14 | 权威重验拦截；visible/barrier 漏过，组合 barrier 保留 post-U wrong |
| #35 X03 | C10、C14 | 不合作身份写绕过 pin，条件释放拒绝并留下逐切点泄漏 |
| #38 H29a 组合 H1 | C7、C14、C15 | 两路各 9 格 clean，hold/release 各 9；S05 barrier fail-closed 不代表成功消费 |
| #38 C01/C02 | C10、C15 | 各 pin 路径 C01 leak/unreleased 3、starvation 2、deferred 1、unapplied 2；C02 cross 2，原子守卫反事实 INDETERMINATE |
| #38 X03 | C10、C13、C15 | 四路 pin 各 leak/release_rejected 3；三路重验各误拒 3，两路无 U2 各 stale 3 |
| #38 X01/X06 | C9、C13、C15 | X01 五路各 stale/effect_after_revocation 3；X06 auth 拦截，barrier/visible/仅 U 权威各 stale 3 |
| #38 X04/X05 矩阵外 | C7、C14、C15 | INDETERMINATE；不得借用 #35 的误拒/等待行充作 #38 证据 |
| #38 H29d 全表/逐路径 | C7、C10、C15 | C15 的 20 项全表及五路径表须分层核对；post_u_wrong=7，delivered A/None=98/22 |
| #38 与 #35 共享对齐 | C14、C15 | 72 单元 × 39 字段 0 mismatch，仅为归档一致性 |
| #46 R01–R08 / H33a–d | C16 | 回收 72、残留泄漏 24、陈旧重入 21；R06/X03 拒回、R07/X01 再故障、R08/X06 绕队；仅冻结恢复模型 |
| #49 W01–W06 / H34a–d | C17 | 写故障/日志缺口各 63；W03 部分回收残留、W04 补齐但留痕、W05 空回收、W06 未登记 ref；真实系统 INDETERMINATE |

## 5. 观察器与证据门检查清单

### 5.1 真值、交付和 witness

- 记录 `case_id/path/scenario/category/cut/t_u/read_attempted`。
- 记录 `authoritative_valid`、`observed_identity`、`observed_grant`、`delivered`、`payload_match`。
- 记录 `wrong/rejected_valid/missing/revoked_delivery/expired_delivery/identity_mismatch_delivery`。
- 保证 witness 为独立 `query_only` 连接，不读取消费路径的 guard 结果。
- 校验 `wrong == delivered != None and (!authoritative_valid or delivered != 'A')`。
- 校验 `rejected_valid == authoritative_valid and delivered == None`；after-U 事件不得倒算为 U 点 wrong。

### 5.2 撤销可见性与 epoch

- 记录 `revoked/revoked_visible/rev_epoch/visible_epoch/revoke_queue.due_step/delta`。
- 记录 `revocation_lag_steps/delayed_revocation_visible_after_release/queue_bypass`。
- 记录 `revocation_never_visible/other_queue_converged/writer_cooperation`。
- `drain(step)` 只能应用 `due_step <= step`；同步 `visible_epoch=rev_epoch` 后才能删除队列项。
- `rev_epoch != visible_epoch` 表示尚未收敛；不得仅凭 `revoked_visible=0` 判为权威有效。
- 合作队列按计划应在 `t_U+K+delta+2` 内收敛；X03 绕队是明示例外（`benchmark/revocation-barrier-plan.md:121-125`）。

### 5.3 屏障、成本和 U 后事件

- 记录 `barrier_wait_steps/blocked_steps/barrier_timeout/rejected_by_barrier/wait_cap_k`。
- 校验 `t_u = t_u_pre + barrier_wait_steps`，以及完整屏障等待不超过 K。
- closed timeout 必须不交付且 `rejected_by_barrier=1`；open timeout 必须显式记录继续读取。
- `auth_read/auth_epoch` 在当前模型等待为 0；不得将其外推到物理分离授权源。
- 记录 `post_u_revocation/post_u_wrong`，不可并入 U 点 wrong。

### 5.4 消费点、U2 重验与 effect

- 分列 `wrong_delivery_at_U`、`effect_executed` 与 `consumed_stale`，不得将 U 点 wrong 与 effect 时点 stale 合并。
- 以 effect 时点的独立权威 witness 核验 `consumed_stale`；记录 U2 实际步、重验尝试/拦截/拒绝。
- 记录 U2 不可用的 fail-closed 行为及 `false_reject`，并分开有效消费分母。
- barrier 必须记录等待、blocked steps、`K=2`、超时和无关队列；绕队写者要分别核对 visible/barrier 与 authoritative 拦截。
- 队列绕过/永不可见/滞后/无关队列收敛字段只标为调度派生诊断；不得冒充 DB 实测。
- 披露 `identity_mismatch_effect`/`expired_effect` 不穷尽 stale 成因，不得用两者和替代 `consumed_stale`。

### 5.5 pin、释放与泄漏

- 记录 `refs/deferred_writes/unapplied_write/hold_steps/starvation_steps/reader_done`。
- 记录 `release_rejected/cross_incarnation_release/refs_leak/guard_selects/reader_behavior`。
- 身份写仅在 `refs>0` 且写者合作时推迟；授权写不等待 refs。
- 条件释放失败须保留 pin 并记录拒绝/泄漏；仅按 slot 释放须标记跨 incarnation。
- 范围内正常读者应有 `unapplied_write=0`；崩溃和不合作负向对照可保留泄漏（`research/pin-scope.md:56-67`）。

### 5.6 分母、停止条件与归档

- 矩阵应保持 #22 160、#23 360、#24 360、#25 408、#28 60、#35 288、#38 120、#46 120、#49 90 个唯一 case。
- 按 category/path 分层报告 invalid 与 valid 分母；特别保留 #22 pin 分母变化和 #25 H2 的 12+16。
- 核对 WAL、输出不超过 1 MiB、运行不超过 60 秒、无 witness 漂移、无超 K 等停止条件。
- 不拼接失败片段，不局部重跑挑选行，不把回归一致性当作独立预言机或新证据。

### 5.7 pin-revalidate 组合门

- 分开验证 U 点权威读/完整屏障、U2 权威重验/完整屏障、pin 条件释放与合作写推迟三要素。
- 核对两条组合路径 H1 的 wrong/stale 0/0，以及各自 `deferred_writes=2, hold_steps=18`。
- 核对 X01 TOCTOU、X04 不可用、X05 等待/超时、X06 绕队、X03 泄漏/释放拒绝。
- 核对 12 项全表代价；不得用列求和替代逐路径、逐场景和逐切点判据。

### 5.8 pin-revalidate-faults 故障边界门

- 核对 #38 的 120 行、每行 44 字段、唯一 case 和完整 5×8×3 矩阵、冻结顺序、字节与 SHA；
  逐单元 44 字段与冻结 `EXPECTATIONS_JSON` 对齐，不得用列求和替代逐路径/逐场景/逐切点判据。
- H29a 核对两组合路径各 9 格的八项 clean 字段及 `hold_steps=9, release_attempted=9`；
  H1 内 deferred=0，S05 barrier after_u 的 wait=2/timeout=1/effect=0 与三切点 timeout 总和 3 分开。
- H29b 按 C15 的切点数组核对 C01 泄漏、不释放、饥饿、推迟与未落地写；核对 C02 四路
  cross=[0,1,1]、leak/release_rejected=0，及 after_u 重验误拒与无重验 stale 分支；无 pin 对照无 pin 成本。
- 分开核对 X03 四路 pin leak/release_rejected 与三路重验误拒、两路无重验 stale；
  H29c 核对 X01 五路 stale/effect_after_revocation 各 3、X06 两路 auth 拦截与三路漏过。
- X04/X05 在 #38 无行，保持矩阵外 INDETERMINATE；不得将 #35 的五路误拒及屏障成本移入 #38。
- H29d 核对 C15 全表 20 项、五条路径关键合计和 delivered A=98/None=22；
  屏障成本只在组合 barrier，逐路径 wait/timeout/barrier_timeout_total 为 2/1/3，其余路径为 0/0/0。
- 以 case 对齐 #35 的 72 共享单元并逐项比较 39 个继承字段（0 mismatch）；
  区分归档对齐与矩阵外 288 单元实现 parity，不把一致性当作独立证据。
- C02 原子守卫反事实无行，保持 INDETERMINATE；C01/C02 modeled 边界与禁止外推必须随结论保留。

### 5.9 pin-revalidate-recovery 恢复/回收/重入门

- 核对 #46 的 120 行 × 58 字段、146,726 bytes、SHA、唯一 case、5×8×3 矩阵及行顺序；
  从 plan 核对前 44 字段与 #38 同名同序，归档集合与声明一致。
- 按 C16 核对 R01–R08 每单元的 14 个恢复字段、H33a–d、全表 18 项合计与逐路径 24 单元；
  不用全表合计掩盖路径间抵消，不将基阶段 leak/wrong/stale 与恢复后字段混合。
- 分开核对 R02 早扫/过期、R03 无扫描、R04 同代拒绝、R05 新代通过、R06 锚点拒回、
  R07 二次回收/再故障与 R08 权威/可见分支；保留 no-pin 的零泄漏和非零扫描/拒绝成本。
- 审计 PASS 仅表示归档与冻结常量一致；逐步早扫 SQL 行为、真实恢复/租约/回收者、
  文件系统/WAL/并发/多实例/多主机、生产修复/安全批准及 §7 覆盖不能由归档核验。

### 5.10 pin-revalidate-recovery-faults 恢复写故障门（#49）

- 核对 90×69、130,899 B、SHA、唯一 case、5×6×3 矩阵/行顺序与前 58/44 字段兼容。
- 逐单元逐值逐类型比对 `EXPECTATIONS_JSON`；其字节 SHA 须命中设计 v2 冻结值；独立重算 plan `CONFIGURATION_JSON` 的 SHA，并实测 `PROTECTED_SHA256` 的六个 #46 文件。此配置门不执行实现，也不证明运行时常量。
- 核对 C17 的 15 列合计、场景/路径分层、故障点分布、H34a–d 分类、30 行为签名/54 去重行与 W02–W06 行级证据。
- 将日志缺口等式标为记账约定；H34a/d 仅护栏，H34b/c 仅模型内假设；保留五组 NOT_CHECKABLE，不能批准真实系统恢复安全。

## 6. 观察器、消费端与 v0.4 的责任边界

观察器负责暴露第 5 节的结构化字段、独立 witness 真值和成本，使证据门能区分“内容相同”与
“当前仍有效”。证据门负责验证不变量、分母和停止条件，但不能替消费端选择真实 U 点。

消费端负责在 U 点采用复合身份与授权原子读，选择符合 C4/C8/C10 前提的权威读或完整屏障，
处理 fail-closed 误拒、fail-open 风险和 pin 泄漏，并依据 C9/C13 在 U/U2 与数据库外真实 effect
之间保留新的校验或端到端事务边界。

本契约不并入或改写 v0.4 验收。v0.4 官方条件仍是双架构 Linux 重放、成功/失败/超时/
日志受阻/控制器终止场景、事件格式冻结、故障注入、无残留进程和可核对结果
（`ROADMAP.md:10,15`；`releases/0.4-plan.md:3,7-12`）。本文只可作为研究参考。

## 7. 未验证与禁止外推

以下均未由 #22–#25、#28、#35、#38、#46 与 #49 验证：真实线程或进程竞争、实际崩溃恢复、网络与分区、复制延迟、
时钟漂移、跨事务域、多对象事务、分布式一致性、真实身份认证、性能与 SLA、写者饥饿概率、
生产安全、Linux 双架构字节一致性以及任何厂商缓存、内存或服务实现。

不得将 `delta=1` 写成一毫秒，不得将 `6/27` 写成错误概率，不得以一次确定性矩阵推断吞吐，
也不得因 payload 仍为 `A` 而降低授权错误等级。物理授权源分离、无界传播和 U 后外部消费
需要新的模型、预注册和独立证据。

#38 的 H29a–d SUPPORTED 也只限冻结模型。C01 仅模拟持有期间读者不释放，
不验证真实进程崩溃、恢复或租约回收；C02 仅模拟非原子 slot-only 降级与重用，
不验证文件系统撕裂、WAL 恢复、多实例或多主机。不得将 H29a clean 外推为故障安全，
也不得将 C02 无行的原子守卫反事实从 INDETERMINATE 升格为已验证。

#46 的 H33a–d 同样只限冻结确定性模型；脚本恢复、整数步租约及 reaper 计数
不验证真实崩溃恢复/租约回收、文件系统/WAL、并发、多实例、多主机。不得以回收 72
掩盖剩余泄漏 24 与陈旧重入 21；C16 不是生产修复、安全批准或 §7 已覆盖。

A28/#49 仅增加恢复写者故障模型；假想非原子提交与脚本化状态转移不是 SQLite 单事务崩溃语义。
包括继承事务边界的 mid_release，真实系统仍 INDETERMINATE；未新增真实崩溃、撕裂、WAL/fsync、并发、多实例或生产修复证据。

## 8. 勘误与历史转述更正

1. #24 的 0 wrong 属于 `pin_atomic_use`、`pin_atomic_cond`、`use_atomic` 三条路径各 0/40；
   `pin_auto` 与 `pin_cond_release` 各为 11/40。条件释放只改变拒绝与泄漏表现。
2. #23 旧评审记录的 `use_atomic_barrier 0/27`、215,305 bytes 和旧 SHA 已被当前 main 覆盖；
   当前两条原子路径均为 6/27，归档 215,281 bytes，SHA 以第 9 节为准。
3. #24 H1 的 8→11 是设计计数错误；N03 `crash_never_release` 不可能同时满足释放预测，
   N04 无身份写者不产生四步饥饿，X01 因预留失败/写被推迟而无 wrong。H2a 成立，H2b/H2c 不全成立。
4. #25 计划 `benchmark/revocation-barrier-plan.md:103` 的 9 invalid + 19 valid 是聚合分母笔误；
   witness 和逐行证据是 12 invalid + 16 valid，分子与行为断言不变（`research/revocation-barrier.md:47-56`）。
5. #22 条件读取 0/12 有代号单调与同事务域前提；reuse 为 3/4 调度行误认；pin 2/6 因
   八次推迟改变分母，不能与 once 6/12 直接比较；首轮 0 行不进入证据。
6. #28 的 `t_e=2` 只是设计正文措辞偏差；冻结场景表和实现均用 `t_e=1`。
   plan 停止条件漏项与权威读多余 drain 无行差异也仅是披露，不改变 H1/H2 判定。

## 9. 引用核对与只读复核命令

以下命令只复核已归档证据，不生成新样本；回归测试即使通过也不构成新证据。

```sh
wc -l -c benchmark/check-use-results.jsonl \
  benchmark/lease-scope-results.jsonl \
  benchmark/pin-scope-results.jsonl \
  benchmark/revocation-barrier-results.jsonl \
  benchmark/consume-revalidation-results.jsonl \
  benchmark/pin-revalidate-results.jsonl \
  benchmark/pin-revalidate-faults-results.jsonl \
  benchmark/pin-revalidate-recovery-results.jsonl \
  benchmark/pin-revalidate-recovery-faults-results.jsonl
shasum -a 256 benchmark/check-use-results.jsonl \
  benchmark/lease-scope-results.jsonl \
  benchmark/pin-scope-results.jsonl \
  benchmark/revocation-barrier-results.jsonl \
  benchmark/consume-revalidation-results.jsonl \
  benchmark/pin-revalidate-results.jsonl \
  benchmark/pin-revalidate-faults-results.jsonl \
  benchmark/pin-revalidate-recovery-results.jsonl \
  benchmark/pin-revalidate-recovery-faults-results.jsonl
nl -ba research/check-use.md | sed -n '11,44p'
nl -ba research/lease-scope.md | sed -n '14,99p'
nl -ba research/pin-scope.md | sed -n '5,83p'
nl -ba research/revocation-barrier.md | sed -n '5,80p'
nl -ba research/consume-revalidation.md | sed -n '3,84p'
nl -ba benchmark/consume-revalidation-plan.md | sed -n '1,120p'
nl -ba research/pin-revalidate.md | sed -n '1,120p'
nl -ba benchmark/pin-revalidate-plan.md | sed -n '1,180p'
nl -ba research/pin-revalidate-faults.md | sed -n '1,120p'
nl -ba benchmark/pin-revalidate-faults-plan.md | sed -n '1,180p'
nl -ba research/pin-revalidate-recovery.md | sed -n '1,180p'
python3 -m benchmark.validity_audit --archives '#46'
/usr/bin/python3 -m benchmark.validity_audit --archives '#49'
nl -ba research/pin-revalidate-recovery-faults.md | sed -n '1,126p'
/usr/bin/python3 -m unittest -v test_validity_audit test_pin_revalidate_faults test_pin_revalidate_recovery
```

当前 SHA-256 为：#22 `4bb2d7151a9fe1b72fb45b5ffa08c98f7519014c8e448216d97c699fe9a261db`；
#23 `b6d8dd8da767aca21f264cfcc4178a570cd6dc34596f978621d5bcd2b8eb184d`；
#24 `811b174d3c75441c9c0dc097ebf6ae0afc9f85c6f714fd33351ae5e0eed1ae23`；
#25 `eb93de7fd01a7b252433dab4bf75a7244b7fdc54a957feeb4f298d9c9956e479`；
#28 `1103e883e0bf7c6008cf58866f597cb49b9da7f9616cc12598a634ae7a174e89`；
#35 `05e976e9a8d7fb5fc8cda656a7312cde9d723c121b4c21bbac8f4bfcad24c5d3`；
#38 `fafc3c62a4c01214d5a0a6226013c2c87a55ae6c13be9f035d1c32edbc4ed6e2`；
#46 `5771354ca673fc0b4a9e964e6cc7a70febe035658b7948d1a14b53dccb2d11a8`。

#49 `11c2debae4441fe2d76f99fb79e5bd3f22fa712afbda132efd0d2bbe279f2f70`；协议 `EXPECTATIONS_SHA256` 与 `CONFIG_SHA256` 见 C17。

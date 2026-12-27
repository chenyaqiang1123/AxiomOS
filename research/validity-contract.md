# 当前有效性与授权边界契约（研究综合）

## 0. 定位、不声称与引用方式

本文是一份研究性契约与边界综合，整理 #22–#25 已归档的反例、观察器字段和适用前提。
它不改写四份报告的历史结论，不增加样本或实验，也不是 AxiomOS v0.4 的官方发布承诺。
原始报告与归档仍是事实来源；本文只提供可稳定引用的条款编号 C1–C12。

后续设计、实验或评审可写“满足 C3 的 U 点原子绑定读取”或“违反 C10 的写者合作前提”，
但必须同时保留相应前提、失效条件和原始证据引用。范围内的 `0 wrong` 不等于普适安全证明。

**English summary.** This research contract consolidates the existing #22–#25 evidence.
It defines current validity at the actual use point, separates object identity from authority,
and records the boundaries of atomic reads, revocation barriers, and cooperative pins.
It adds no evidence and makes no production, distributed-systems, or v0.4 release claim.

## 1. 调研范围与证据基线

本综合只使用仓库当前版本的四份报告及其归档。错误交付的分母是 witness 在 U 点判定为无效的请求，
误拒的分母是 U 点仍有效的请求；这些计数不是随机样本或错误概率。

| 来源 | 当前归档 | 关键结果与边界 |
|---|---|---|
| #22 `check-use` | 160 行，38,103 bytes | `once 6/12`、`recheck 3/12`、`snapshot 8/12`、`pin 2/6`、条件读取 `0/12`；pin 推迟 8 次写入，故 2/6 不可与 6/12 直接比较（`research/check-use.md:13,19-32`） |
| #23 `lease-scope` | 360 行，215,281 bytes | `use_atomic` 与 `use_atomic_barrier` 当前均为 `6/27 wrong, 0/21 rejected_valid`；不是旧评审的 0/27（`research/lease-scope.md:14-21,42-55,78-79`） |
| #24 `pin-scope` | 360 行，291,967 bytes | `pin_atomic_use`、`pin_atomic_cond`、`use_atomic` 各 `0/40`；`pin_auto`、`pin_cond_release` 各 `11/40 wrong`（`research/pin-scope.md:5-24`） |
| #25 `revocation-barrier` | 408 行，317,749 bytes | H1 为 24 invalid + 16 valid；H2 实测 12 invalid + 16 valid，而非计划表的 9+19（`research/revocation-barrier.md:12-25,27-56,60-61`） |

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

## 3. 契约条款 C1–C12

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

### 5.4 pin、释放与泄漏

- 记录 `refs/deferred_writes/unapplied_write/hold_steps/starvation_steps/reader_done`。
- 记录 `release_rejected/cross_incarnation_release/refs_leak/guard_selects/reader_behavior`。
- 身份写仅在 `refs>0` 且写者合作时推迟；授权写不等待 refs。
- 条件释放失败须保留 pin 并记录拒绝/泄漏；仅按 slot 释放须标记跨 incarnation。
- 范围内正常读者应有 `unapplied_write=0`；崩溃和不合作负向对照可保留泄漏（`research/pin-scope.md:56-67`）。

### 5.5 分母、停止条件与归档

- 矩阵应保持 #22 160、#23 360、#24 360、#25 408 个唯一 case。
- 按 category/path 分层报告 invalid 与 valid 分母；特别保留 #22 pin 分母变化和 #25 H2 的 12+16。
- 核对 WAL、输出不超过 1 MiB、运行不超过 60 秒、无 witness 漂移、无超 K 等停止条件。
- 不拼接失败片段，不局部重跑挑选行，不把回归一致性当作独立预言机或新证据。

## 6. 观察器、消费端与 v0.4 的责任边界

观察器负责暴露第 5 节的结构化字段、独立 witness 真值和成本，使证据门能区分“内容相同”与
“当前仍有效”。证据门负责验证不变量、分母和停止条件，但不能替消费端选择真实 U 点。

消费端负责在 U 点采用复合身份与授权原子读，选择符合 C4/C8/C10 前提的权威读或完整屏障，
处理 fail-closed 误拒、fail-open 风险和 pin 泄漏，并在数据库之外的真实执行点依据 C9 再校验。

本契约不并入或改写 v0.4 验收。v0.4 官方条件仍是双架构 Linux 重放、成功/失败/超时/
日志受阻/控制器终止场景、事件格式冻结、故障注入、无残留进程和可核对结果
（`ROADMAP.md:10,15`；`releases/0.4-plan.md:3,7-12`）。本文只可作为研究参考。

## 7. 未验证与禁止外推

以下均未由 #22–#25 验证：真实线程或进程竞争、实际崩溃恢复、网络与分区、复制延迟、
时钟漂移、跨事务域、多对象事务、分布式一致性、真实身份认证、性能与 SLA、写者饥饿概率、
生产安全、Linux 双架构字节一致性以及任何厂商缓存、内存或服务实现。

不得将 `delta=1` 写成一毫秒，不得将 `6/27` 写成错误概率，不得以一次确定性矩阵推断吞吐，
也不得因 payload 仍为 `A` 而降低授权错误等级。物理授权源分离、无界传播和 U 后外部消费
需要新的模型、预注册和独立证据。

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

## 9. 引用核对与只读复核命令

以下命令只复核已归档证据，不生成新样本；回归测试即使通过也不构成新证据。

```sh
wc -l -c benchmark/check-use-results.jsonl \
  benchmark/lease-scope-results.jsonl \
  benchmark/pin-scope-results.jsonl \
  benchmark/revocation-barrier-results.jsonl
shasum -a 256 benchmark/check-use-results.jsonl \
  benchmark/lease-scope-results.jsonl \
  benchmark/pin-scope-results.jsonl \
  benchmark/revocation-barrier-results.jsonl
nl -ba research/check-use.md | sed -n '11,44p'
nl -ba research/lease-scope.md | sed -n '14,99p'
nl -ba research/pin-scope.md | sed -n '5,83p'
nl -ba research/revocation-barrier.md | sed -n '5,80p'
```

当前 SHA-256 为：#22 `4bb2d7151a9fe1b72fb45b5ffa08c98f7519014c8e448216d97c699fe9a261db`；
#23 `b6d8dd8da767aca21f264cfcc4178a570cd6dc34596f978621d5bcd2b8eb184d`；
#24 `811b174d3c75441c9c0dc097ebf6ae0afc9f85c6f714fd33351ae5e0eed1ae23`；
#25 `eb93de7fd01a7b252433dab4bf75a7244b7fdc54a957feeb4f298d9c9956e479`。

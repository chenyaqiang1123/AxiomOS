# A28：pin-revalidate 恢复期写入故障

90×69 冻结模型逐值、逐类型复现设计 v2；H34a/H34d 的 SUPPORTED 仅表示结构性不变量 / 回归护栏通过，H34b/H34c 的 SUPPORTED 表示模型内可经验证伪假设通过。恢复写故障没有改变已执行交付正确性，但引入部分回收残留、审计缺口、幻影 lease 与未登记 ref。

> 非原子恢复写者假设，非 SQLite 事务语义；真实单事务崩溃整体回滚 → 真实系统 INDETERMINATE

观测单位是 **90 = 30 个 path×scenario 行为单元 × 3 切点复制**，禁止当作 90 个独立观测；30 个组合也不是统计独立随机采样。排除 case_id/cut/三个基阶段时间字段后有 30 个行为签名；只去 case_id/cut 后有 54 个不同行。before_v/after_v 成对相同；barrier 路径三个 cut 的 t_u 均为 1。

## 写者边界与逐点分类

| 故障点 | 分类 | 提交后脚本化中断位置 | 丢失部分 |
| --- | --- | --- | --- |
| pre_log | 假想非原子写者：拆分 #46 单事务 | scan 的 refs/lease 状态已完成 | scan log；no_pin 也触发 |
| mid_scan | 假想非原子写者：拆分 #46 单事务 | 按 ORDER BY session 回收 R1 后、处理到期 R2 前 | 剩余回收与 scan log；no_pin 惰性 |
| mid_release | 继承 #46 的两个已提交事务之间边界；仅增加崩溃时机 | effect 后 refs-1 提交，lease 仍 crashed | released 状态与收尾 log；no_pin 惰性 |
| mid_lease | 假想非原子写者：拆分 #46 单事务 | refs+1 提交，尚未插入 R2 | lease、该次 U/U2/effect 与 log；no_pin 惰性 |

以下对照展示 W03/W04 的恢复结果，不代表真实 SQLite 崩溃：

```mermaid
flowchart TD
    A[两个到期孤儿 R1 与 R2] --> B[mid_scan：回收 R1 后脚本化中断]
    B --> C[W03：停止，refs=1，R2 crashed]
    B --> D[W04：scan@32 重试]
    D --> E[refs=0，R2 reclaimed；partial 与 log gap 保留]
```

所有场景使用真实 sqlite3 表、三连接、WAL、query_only 观测连接和显式事务；单进程整数绝对步，不使用睡眠、随机数或上游 benchmark import。基阶段无身份/授权事件，交付发生于步 3/4，恢复发生于步 10–32。W01 为无故障控制，W02 为审计写控制，W03/W04 为部分回收不重试/重试配对，W05/W06 为撕裂释放/未登记 ref 控制。

## 判定与归因

| 编号 | 证据性质 | 判定 | 结果 |
| --- | --- | --- | --- |
| H34a | 结构性不变量 / 回归护栏 | SUPPORTED | 90/90 delivered=A、effect_executed=1；错误交付、stale effect/reentry、释放拒绝等冻结零值均为 0；u2_attempts=54 |
| H34b | 模型内可经验证伪假设 | SUPPORTED | 63 次写故障；24 ref 残留仅来自 W03 未重试和 W06 未登记，各 12 |
| H34c | 模型内可经验证伪假设 | SUPPORTED | W04 的后续 scan 回收 R2，泄漏归零；partial/log gap 历史仍保留；W06 无 lease 背书，scan 无法回收 |
| H34d | 结构性不变量 / 回归护栏 | SUPPORTED | 30 组切点的其余 64 字段相同；no_pin 除 pre_log 外惰性；四条 pin 路径恢复汇总对称 |

全矩阵通过独立冻结 oracle，并要求两次独立运行与归档 SHA 一致。完整、可信、对齐的值/类型反例优先判 COUNTEREXAMPLE；缺失、形状/顺序漂移、SHA/配置/保护漂移、超限或被改的期望均不能支持结论（INDETERMINATE）。修改期望的独立 oracle 反例测试与生产协议拒绝篡改 oracle 是不同测试，不能以修订期望消除反例。

### 6.3 关键分解（由本实现与归档复核，与冻结 JSON 一致）

分场景（每场景 15 单元 = 5 路径 × 3 切点）：

| sid | write_faults | log_rows | log_gaps | reclaimed | leaked | partial | empty | stale | untracked | mismatch | post_fault_scans | anomalies | blocked | ok | post_rec_crash |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| W01 | 0 | 60 | 0 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 15 | 0 |
| W02 | 15 | 45 | 15 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 15 | 0 | 15 | 0 |
| W03 | 12 | 33 | 12 | 12 | 12 | 12 | 0 | 0 | 0 | 0 | 0 | 24 | 0 | 15 | 15 |
| W04 | 12 | 48 | 12 | 24 | 0 | 12 | 0 | 0 | 0 | 0 | 12 | 24 | 0 | 15 | 15 |
| W05 | 12 | 33 | 12 | 12 | 0 | 0 | 12 | 12 | 0 | 0 | 12 | 36 | 0 | 15 | 0 |
| W06 | 12 | 48 | 12 | 12 | 12 | 0 | 0 | 0 | 12 | 12 | 0 | 36 | 12 | 3 | 0 |
| **合计** | **63** | **267** | **63** | **84** | **24** | **24** | **12** | **12** | **12** | **12** | **24** | **135** | **12** | **78** | **30** |

分路径（18 单元）：4 条 pin 路径各 `write_faults=15, log_rows=51, log_gaps=15, reclaimed=21, leaked=6, partial=6, empty=3, stale=3, untracked=3, mismatch=3, post_fault_scans=6, anomalies=33, blocked=3, ok=15, post_rec_crash=6`；`no_pin_u2_auth` 为 `write_faults=3, log_rows=63, log_gaps=3, anomalies=3, ok=18, post_rec_crash=6`，其余全 0。no_pin 的 W03/W04 共 6 单元 `post_recovery_crash=1` 仅表示 `crash_after` 选项被置位，无 lease 状态变化；不是 lease 写故障证据。

其他全表读数：`lease_expired=72`（仅 4 条 pin 路径 × 18）、`unreleased_on_crash=72`、`refs_leak` 合计 72（pin 1×18×4）、`recovery_steps=330`、`reaper_scans=150`、`reaper_early_scans=36`、`reclaim_rejected_identity=0`、`reentry_attempts=90`、`incarnation_reused=0`、`post_release_crash=0`、`delivered='A'` 90/90、`u2_attempts=54`、`crash_reader=90`。

**与 #46 兼容性实测**（只读对比 `benchmark/pin-revalidate-recovery-results.jsonl`）：本实现 W01 行的前 44 字段与 #46 `R02` 行逐值相同（5 路径 × 3 切点 = 15 组，0 差异；`case_id/scenario/layer` 不计）；#46 的 14 个恢复字段中 11 个相同，仅 `recovery_steps`（4 vs 3）、`reentry_attempts`（1 vs 0）、`reentry_ok`（1 vs 0）因 W01 多一个 `reentry_new` 而不同，属设计预期。


## SQL 边界与 P3 注记

直接 SQL 检查四条 pin 路径：W03 结束 refs=1、R2 crashed；W04 refs=0、R2 reclaimed；W05 R2 reclaimed 且 reclaim_empty=1；W06 refs=1 且没有 R2 行。no_pin W03–W06 去掉注入选项后，recovery_log 的行及输出完全相同。反序插入 R2/R1 后仍先回收 R1，扫描步 11 不回收、步 12 到期。

- `recovery_log_gaps == write_faults == 63` 是记账约定/实现不变量，不是独立经验支持。
- `recovery_anomalies=135` 是非去重加权指数。stale_lease_reclaims 是 reclaim_empty 的子集；W06 mismatch 从 untracked ref 派生；W05/W06 指数 3 各对应两类底层事件。
- no_pin W03/W04 的 `post_recovery_crash=1` 仅表示 crash_after 选项置位，没有 lease 状态变化；mid_release 的 post_recovery_crash 仍为 0。
- W06 只拒绝该次被中断的重入，不是持续拒入。SQL 扩展检查在 20/24/30 步 scan 后 ref 仍残留，但步 32 新 reentry 可以成功，完成后仍残留 1 ref。

## 实际执行的变异

8 个实现代码路径变异 + 3 个独立期望变异，共 **11 个**；均触发目标断言失败，由测试捕获，不改磁盘上的实现或冻结期望。实现变异通过内存中编译修改后的源代码执行 SQL，未以修改输出行代替模型改变。

| 变异 | 实际观测 / 被捕获断言 |
| --- | --- |
| 禁用 mid_scan 中断分支 | W03 泄漏 1→0，冻结 oracle COUNTEREXAMPLE |
| mid_scan 改为 rollback | W03 refs=2、partial=0、log gap=0，冻结 oracle COUNTEREXAMPLE |
| 不记录 torn session | stale_lease_reclaims 合计 12→0 |
| mid_lease 先插 lease 再 refs+1 | SQL 存在 R2 crashed；untracked/mismatch 合计均变 0 |
| pre_log 先提交 log 再改状态 | W02 log_rows=4、gap=0 |
| 恢复脚本改相对 t_effect | 从假定 effect@2 重定位脚本，scan@10 变为 11/12，跨越租约到期点；64 字段切点护栏失败 |
| no_pin 错误触发 mid_lease 拒入 | no_pin 惰性护栏失败 |
| 基阶段交付错误 payload B | wrong_delivery_at_U>0，H34a 正确性护栏失败 |
| W02 期望 log_gaps+1 | 独立 oracle COUNTEREXAMPLE |
| W04 期望 leaked+1 | 独立 oracle COUNTEREXAMPLE |
| W06 期望 untracked+1 | 独立 oracle COUNTEREXAMPLE |

相对时间变异明确使用 `step_v = t_effect + step_v - 2`，并非声称任意时间平移都必然改变输出；本变异有意跨越 expiry 判定边界。上述三个期望变异仅在测试副本中执行；另有协议测试确认被修改的 plan EXPECTATIONS_JSON 判 INDETERMINATE。

## 复核与采集

Pinned 环境：`/usr/bin/python3`，Python 3.9.6 (default, Nov 10 2026, 20:15:48)，Clang 21.0.0 (clang-2100.5.3.3)，SQLite 3.54.0，Darwin；临时 SQL 库位于 /tmp，可由 SCRATCH_DIR 覆盖。不依赖 Python 3.10+ 语法。

归档：90 行 × 69 字段，**130,899 B**；排序键紧凑 UTF-8 JSONL，每行一个换行。

- SHA-256：`11c2debae4441fe2d76f99fb79e5bd3f22fa712afbda132efd0d2bbe279f2f70`
- EXPECTATIONS_SHA256：`1703fbac9d6e517fa7de15f3b62fd9f63e284f0700df812420ee41ff8279143e`（24,574 B，设计 v2 原文）
- CONFIG_SHA256：`44c8c967f2ccc4e396d45c68bff794a9b9a8b38685e1d29f6d0b362c696e4636`

```sh
/usr/bin/python3 -m benchmark.pin_revalidate_recovery_faults
/usr/bin/python3 -m benchmark.pin_revalidate_recovery_faults --out "$(mktemp -d)"
a28_capture_dir=$(mktemp -d)
/usr/bin/python3 -m benchmark.pin_revalidate_recovery_faults_capture --out "$a28_capture_dir/r.jsonl"
cmp benchmark/pin-revalidate-recovery-faults-results.jsonl "$a28_capture_dir/r.jsonl"
shasum -a 256 benchmark/pin-revalidate-recovery-faults-results.jsonl
wc -l -c benchmark/pin-revalidate-recovery-faults-results.jsonl
/usr/bin/python3 -m unittest test_pin_revalidate_recovery_faults
/usr/bin/python3 -m unittest test_pin_revalidate_recovery test_pin_revalidate_faults test_validity_audit
/usr/bin/python3 -m benchmark.validity_audit
```

新套件 39 tests，全部 OK（含 R32 新增 `test_other_protected_scope_v1_1`）；包含两次 CLI --out 与两次 capture 的 cmp、逐类型 oracle、直接 SQL、11 个变异、三态协议、初次归档缺失暂挂、重放失败阻止发布、目标已存在/悬空链接拒绝、生成器/fsync/replace 故障清理、精确字节上限、发布前保护复核与 flush/fsync/replace 顺序。R31 时点旧回归 156 tests，全部 OK；当时审计为 271 = 222 PASS / 49 NOT_CHECKABLE / 0 FAIL（#46 24/4，#38 22/8）。

采集器单发布者契约：同目录 mkstemp，逐行检查数量/字节，独立第二轮重放、冻结 JSON 与保护 SHA 检查，flush+fsync 后 os.replace；失败清理临时文件，拒绝现存目标。首次采集只允许暂挂 archive missing，并仍报告 INDETERMINATE；不声称支持并发发布者之间的原子 no-clobber。

## 兼容性、边界与停止条件

#38 的 X01/X03/X06/C01/C02 和 #46 的旧结论未重开、未消除。#46 的 refs_leaked_after_recovery=24、refs_reclaimed=72、reentry_stale=21 保持；A28 的 24 个残留来自不同的新机制，不能跨矩阵混加或解读为修复效果。六个 #46 文件及其他 §8 保护文件的实测 SHA 均与冻结 plan 相同。R31 时点 validity-contract C1–C16、validity-audit、Makefile 与所有其他既有文件未改；R32 A30 已新增 A28（PR #49）的 validity-audit 覆盖与 validity-contract C17，保护范围修订为其前置。

模型未做真实进程终止、WAL 崩溃恢复、文件系统撕裂、fsync 时序故障、线程/进程竞争、网络或多实例实验。脚本化崩溃不是进程终止；计数不是概率、延迟、吞吐或生产恢复时间。四点（包括继承边界的 mid_release）的真实系统结论均为 INDETERMINATE。冻结 TTL=12、grant horizon=40、K=2 与脚本步数不是生产参数，本报告不是生产修复或安全批准。

遇到值反例即报告 COUNTEREXAMPLE，不改期望；重放不稳定、字节/行数/字段/配置/SHA 漂移、保护文件变化、无法兼容前 58 字段、需要模型外事实时停止发布并报告 INDETERMINATE。README 前镜像不符或不是单行追加时停止索引发布。

README 最后仅追加一行索引，原有字节保持完整前缀。追加前完整镜像以 UTF-8 JSON 字符串保存于 plan；当前（plan v1.2，R43/A34）README_BEFORE_SHA256=`add7c747d2b6f375e678c17d0fb4e5228bf163a17edc175dc5bd8645104609de`（v1.1 历史值见 R43 节）。仅六个新文件和这一行索引在本任务范围内；未提交、未推送。

## R32 保护范围修订（plan v1.1）

2027-01-02：A28（PR #49）调整 OTHER_PROTECTED_SHA256 与派生 CONFIG_SHA256，同时新增 exact-membership 元数据测试 `test_other_protected_scope_v1_1`（套件 38→39）并改写 config 说明句。移出 A30 合法更新的 `benchmark/validity_audit.py`、`research/validity-audit.md`、`research/validity-contract.md`、`test_validity_audit.py`，避免每次审计更新都触发 A28 INDETERMINATE；保留 Makefile 与 #38 的 plan、归档、实现、capture、研究记录、测试共 7 项，原 SHA 不变，#46 六项仍冻结。EXPECTATIONS_JSON、归档、JSONL 签名、矩阵、字段、H34a–d 语义与证据分层均未改；A28 结论未变，真实系统证据未增强。

对上述 4 个 validity 文件，plan v1.1 受控取代（controlled supersession / supersedes）设计 v2 §8 的枚举，依据为设计 v2 §7 将 A28（PR #49）/C17 审计与契约覆盖留给后续轮次的分工；其余 §8 文件与 `PROTECTED_SHA256` 六个 #46 文件仍冻结。R32 A30 已新增 A28（PR #49）审计覆盖 **32 = 27 PASS / 5 NOT_CHECKABLE**，全量审计 **303 = 249 PASS / 54 NOT_CHECKABLE / 0 FAIL**，契约扩展为 C1–C17（新增 C17）。当前合并回归 **230 = 156+39+18+17 tests，全部 OK**。

审计链锚定（audit-chain anchoring）：A28（PR #49）的锚点为归档 90×69 / 130,899 B / SHA `11c2deba…`、`EXPECTATIONS_SHA256=1703fbac…`、plan v1.1 的 `CONFIG_SHA256=44c8c967…`（完整摘要见上文）与六个 #46 `PROTECTED_SHA256`；移出 A28 `OTHER_PROTECTED_SHA256` 的 4 个 governance 文件由 `validity-audit` 自身测试与契约评审维护。归档、期望、签名与矩阵未变。

## R43 前缀受控取代（plan v1.2）

2027-01-02：A34 将 README 契约/审计段同步到 C1–C17/#49；plan v1.2 仅对 README 前缀镜像作受控取代（controlled supersession），更新 README_BEFORE_JSON 与 README_BEFORE_SHA256。新前缀 10,760 bytes，SHA256 `add7c747d2b6f375e678c17d0fb4e5228bf163a17edc175dc5bd8645104609de`；v1.1 历史值为 `75326758085910e417fa0215d95a0987174e78a3c39f579e5123e51bc83a6ecb`。README 末尾仍恰好一行 A28 索引，390 bytes（含末尾换行）保持原样。

A28 归档 90×69 / 130,899 B / SHA `11c2debae4441fe2d76f99fb79e5bd3f22fa712afbda132efd0d2bbe279f2f70`、EXPECTATIONS_JSON（`EXPECTATIONS_SHA256=1703fbac9d6e517fa7de15f3b62fd9f63e284f0700df812420ee41ff8279143e`）、CONFIGURATION_JSON（`CONFIG_SHA256=44c8c967f2ccc4e396d45c68bff794a9b9a8b38685e1d29f6d0b362c696e4636`）、`PROTECTED_SHA256`/`OTHER_PROTECTED_SHA256`、矩阵、字段与 H34a–d 语义均未变。R32 v1.1 保护范围修订继续有效；无新真实系统证据，真实系统仍 INDETERMINATE。

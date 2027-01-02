# Research program v0.1 · 研究计划

**Status** — working hypotheses for review. The first pilot measures cost. The central hypothesis is open.

## 连续构建中的版本淘汰

[连续 32 次提交的缓存实验](../benchmark/history.md)追踪直接源文件、头文件、缓存键和目标文件的变化，比较主动释放旧版本与保留旧版本。

## 执行状态复用

[编译状态与工作区切换](../benchmark/build-state.md)对比真实构建过程中的准入与淘汰。下一步验证真实工作流能否提前区分临时试编译和长期切换，并计入获取意图的成本。

## 查询提示的获取成本

[在线补问与超时回退](../benchmark/live.md)比较真实进程间等待和端到端查询交付。

## 任务树核算与接入成本

[在双架构上核对计数更新时机](../benchmark/tree-window.md) · [在单台 x86-64 主机上拆解启动成本](../benchmark/launch-cost.md)

已核对回收前后的可见性。使用独立调度时间线验证窗口偏差仍是正式预测实验的前置条件。

## 多文件构建与缓存容量

[两个 zlib 版本的构建对照](../benchmark/density.md)在相同字节预算下分别检验编译成本信号与淘汰算法。

## 运行时提示与对照实验

[编码智能体的动作类别能否预测工具复用？](../benchmark/agent-intent.md) · [预先指定的对照与追加验证](../benchmark/agent-intent-plan.md)

[可选提示 v1 与预注册草案](hints.md) · [同机争用预实验](../benchmark/contention.md)

同为等待阶段，本地依赖与远程依赖的计算需求可能不同。[双架构预实验](../benchmark/weights.md)显示，在固定项目里提前获知本地计算可以降低预测误差。提前调权未达到扩大试验标准。[控制动作实验](../benchmark/onset.md)在高争用下测到了 CPU 时间转移，同时服务排队延长。下一步在明确的服务尾延迟上限内比较共同达标率。

## 等待期间的执行状态

[保活、暂停和重建的得失](../benchmark/idle.md) · [抖动与误判验证](../benchmark/idle-jitter-plan.md)

## Engineering note 05 · 使用进程文件描述符观察子进程退出

[中文全文](kernel-boundary.zh-CN.md) · [English brief](kernel-boundary.md) · [Exit observation study](../benchmark/exit-watch.md)

比较进程退出通知与事件管道的语义边界。当前未验证设备回收、进程树清理或新内核。

## 容器内存回收与预取

[冻结、按需读入、热区命中与分段预取](../benchmark/box.md)分别比较首个结果、全量完成和控制组内存计费。

## Engineering note 04 · C 测试任务的链接方式、体积约束与回放

[中文全文](capability-delivery.zh-CN.md) · [English brief](capability-delivery.md) · [Delivery experiment](../benchmark/delivery.md)

将能力声明、节点条件和结果验收分开验证。仅覆盖一项可信原生测试及同机回放。

## 工具回访与沙箱恢复

[重复命令、构建产物与恢复代价](../benchmark/tool-replay.md)分开检验工具回访、产物有效性和请求时延。

## Engineering note 03 · 四种观察包的模块组合与启动成本

[中文全文](composable-os.zh-CN.md) · [English brief](composable-os.md) · [Composition protocol](../benchmark/composition.md)

构建产物、启动准入与运行期缺失处理分别验证。当前未验证独立系统镜像、异构设备或跨节点迁移。

## 多容器恢复

[共享内存上限下的读取顺序与排队](../benchmark/burst.md)对照首个结果、全量完成和同核服务尾延迟。

## Working paper 02

[中文全文](execution-state.zh-CN.md) · [English brief](execution-state.md) · [Window experiment](../benchmark/windows.md)

单线程同步区间已完成对照。线程退出、并发工作池和独占控制组的实时核算仍待验证。

## SQLite 查询恢复

[任务范围信息与首结果交付](../benchmark/query.md)比较即时继续、固定等待、内存余量和按范围预留。

## Working paper 01

[中文全文](task-centric-os.zh-CN.md) · [English brief](task-centric-os.md) · [Accounting protocol](../benchmark/accounting.md)

**H1 前置条件**：先核对执行范围和窗口归属。已回收子进程的累计 CPU 时间仅适合辅助结算。短窗口预测必须使用独立校验过的执行时间线，避免把回收时刻当作消耗时刻。

## 编译输入变化和产物复用

[两段提交历史的预处理实验](../benchmark/key-audit.md)区分事后产物相同、编译前识别、实际命中和净时间收益。

## Position paper abstract

An operating system can observe runnable threads and queues but may lack early information about a task's next resource demand. We study whether a cooperative phase label improves decisions beyond recent system measurements. We separate predictive information, control effectiveness and end-to-end cost. A first single-host pilot measures the cost of a Python wrapper and a main-thread affinity policy. We invite replications on both x86-64 and Arm64 and counterexamples where phases add no value.

## 查询范围提示精度

[准确提示、错位提示与固定策略](../benchmark/range.md)比较放行决定与查询交付时间。

## RFC 001 · 阶段信息的增量价值

研究对象是一次任务从提交到完成的全过程。上层智能体决定做什么，节点控制器仅在授权范围内执行资源策略。阶段标签可以附带可选的结构化提示，常规运行时只记录提示，独立实验可检验提示对决策的影响。自然语言、模型隐状态和集群调度不进入本轮实验。

设 X 为决策时刻之前可见的 CPU 利用率、运行队列和历史采样，P 为当时已到达的阶段标签，Y 为未来 100 毫秒的任务 CPU 时间。先比较预测误差，再看采取动作的实际结果。窗口 100 毫秒是候选设计，另测 10 毫秒和 1 秒。

| 编号 | 可检验假设 | 对照与反例 | 否定或收窄条件 |
|---|---|---|---|
| H1 信息 | 加入 P 后能够更准确预测 Y | 相同模型和预算，对比 X、X+P、X+打乱标签。按项目划分训练与测试 | 留出项目平均绝对误差未改善，或打乱标签同样有效 |
| H2 控制 | 在固定核数和负载下，按阶段调整比仅靠 X 的控制提高按时成功率 | 保持执行器一致，比较默认 Linux、静态配置、X 策略、X+P 策略 | 计入接入成本后无净收益，或同机邻居受损超过预设上限 |
| H3 时效 | 延迟和错误标签会缩小可获益范围 | 逐级注入晚到、漏报、错误标签。休眠线程作为负对照 | 收益在真实延迟范围内消失时，收窄适用范围或停止控制 |

**关键反例**：一个阻塞等待的线程本来就不消耗可观的 CPU。缩小其亲和性掩码不会自动释放一颗独占核心。编译子进程还可能独立运行。必须同时测任务树和邻居，才能判断整机收益。

## 身份与故障域

[状态能否复用](state-boundaries.md)比较独立查块和连续扫描，穷举同等副本预算下的故障覆盖，保留双节点零增益和未提交备份的反例。

## Proposed next experiment · 待预注册

1. 固定编译项目版本、工具链、缓存状态和机器配额。增加真实编译与测试回放、可控远程等待、同机延迟敏感服务。至少分别报告单任务与并发争用场景。
2. 已比较直接执行、只记录起止、阶段上报、采样和复用调用进程。下一步在正式负载上计入额外 CPU 时间、长时间运行与背压影响。
3. 独立预实验估算方差。采集正式数据前锁定任务截止时间、邻居尾延迟上限、实际最小收益、样本量及停止条件。以主机和负载分层，以独立批次为重采样单位报告配对差和 95% 置信区间。
4. 主指标为按时成功任务数除以全部提交数。失败与超时计入分母。另报 CPU 秒/成功任务、延迟分布、邻居 P99、丢失事件及残留进程。验证输出一致性。
5. 若预先约定的净收益下界未达标，保持只观测或直接运行。若 H1 成立而 H2 不成立，保留观测研究并重新评估执行器。

## 大模型系统中的执行状态

[训练、推理与智能体的状态有效性](ai-state.md)结合厂商论文、源码与工程接口，用公开轨迹和本地中断反例区分可恢复、可复用和可淘汰。

## Open review

Can a cheaper OS-only signal predict the same transition? Which real tasks produce useful labels early enough? Submit a [replication](../CONTRIBUTING.md) including negative outcomes. See [related work](../REFERENCES.md) and the [pilot](../benchmark/README.md). No priority or novelty claim is made.
## 分片前缀恢复

[中断后复核目录](prefix-resume.md)及其[范围评估](prefix-resume-scope.md)比较请求身份、分片代号和全量批读，保留代号复用及查询次数增加的反例。

## 当前有效性契约（研究综合）

[当前有效性与授权边界契约](validity-contract.md)综合 #22–#25、#28 consume-revalidation、#35 pin-revalidate、#38 pin-revalidate-faults、#46 pin-revalidate-recovery 与 #49 pin-revalidate-recovery-faults（A28）的既有证据与反例，在 C1–C16 基础上扩展为 **C1–C17** 提供稳定条款：C15 记录 #38 的故障声称边界，C16 记录 #46 的恢复/租约回收/重入边界，C17 记录 #49 的恢复期写入故障边界（H34a/d 为护栏、H34b/c 为模型内假设，真实系统仍 INDETERMINATE）：
[验证与使用](check-use.md)、[授权租约范围](lease-scope.md)、[pin 与条件释放](pin-scope.md)及其[勘误与边界](pin-scope-erratum.md)、
[撤销屏障](revocation-barrier.md)、[consume-revalidation](consume-revalidation.md)。后续的 [pin-authority](pin-authority.md) 归档组合核对 pin 与授权路径，[pin-revalidate](pin-revalidate.md) 核对 pin 与 U2 重验的组合边界。该契约是研究边界与观察器条款，不改写 v0.4 发布验收条件。

[pin-revalidate-faults](pin-revalidate-faults.md) 以 H29/C01/C02 冻结矩阵记录 pin、U/U2 重验与崩溃、不合作写入和 slot-only 重用的组合故障边界。
[pin-revalidate-recovery](pin-revalidate-recovery.md) 以 H33a–d 的 120 单元冻结矩阵记录恢复、租约回收与重入边界。

## 当前有效性契约审计

[可执行归档审计](validity-audit.md)只读核对 #22–#25、consume-revalidation #28、pin-authority #30、pin-revalidate #35、pin-revalidate-faults #38、pin-revalidate-recovery #46 与 pin-revalidate-recovery-faults #49（A28）的字段代数、分层分母与固定摘要；PASS 不代表独立重跑 DB 或 witness。

- [pin-revalidate 恢复期写入故障](pin-revalidate-recovery-faults.md)：A28 90×69 冻结矩阵、恢复故障归因与非原子写者边界。 A30 将 #49 / A28 recovery-faults 纳入[契约 C17](validity-contract.md)与[归档审计](validity-audit.md)，在 C1–C16 基础上扩展为 **C1–C17**；H34a/d 为护栏，H34b/c 为模型内假设，真实系统仍 INDETERMINATE。

# AxiomOS｜面向智能体任务生命周期的操作系统研究与工程实践

[版本治理](GOVERNANCE.md) · [变更记录](CHANGELOG.md) · [发行版本](https://github.com/chenyaqiang1123/AxiomOS/releases) · [v0.4 验收计划](releases/0.4-plan.md)

[English](README.md) · [研究计划](research/README.md) · [实验数据](benchmark/pilot-1.json) · [工程部署](deploy/README.md) · [路线图](ROADMAP.md)

**当操作系统知道任务在做什么阶段的工作时，能否在同样的资源预算内，让更多任务按时完成？**

以编码智能体为例。编译时可能有多个子进程争抢 CPU，等待远程模型时主线程可能已经休眠。两者都可以上报阶段，但只有当系统能据此采取有效动作，且收益足以覆盖上报和控制成本时，这些信息才值得使用。

## 临时试编译应该保留哪些旧状态？

[编译状态复用实验](benchmark/build-state.md)中，同样的前八次请求，后续去向决定了保留旧产物的得失。暂停两次写入在返回旧版本时节省约 26–27 毫秒，长期切换时多耗约 28–30 毫秒。仅为受控编译实验。

## 提前调权，谁更快，谁在等待？

[两档争用实验](benchmark/onset.md)中，低负载下未测到稳定加速。高负载下，提前 50 毫秒调权让计算任务早约 14 毫秒完成，同机服务尾延迟增加约 2.6–2.8 毫秒。双机推进条件未满足，运行时保持原有策略。

## 预测更准，调权能让更多任务按时完成吗？

[双架构五组调权实验](benchmark/weights.md)中，脚本准确预告本地编译，降低了未来 100 毫秒 CPU 用量的预测误差。与仅用系统信号相比，任务按时且服务达标的次数在 x86-64 上从 4/12 降到 2/12，在 Arm64 上从 11/12 降到 9/12。继续保留只观测路径。

## 同预算编译实验

[单机五组对照](benchmark/equal-budget.md)中，真实提示组在 8 轮内均比系统信号组慢，服务尾延迟仅有 4 轮更低。该实验只在编译器启动时选择 CPU 亲和性，没有验证控制组动态调权或生产收益。

## 降低观察成本，核对任务树用量

[启动成本拆解](benchmark/launch-cost.md) · [双架构控制组实验](benchmark/tree-window.md) · [接入与回退](deploy/README.md)

在已有 Python 进程中调用观察接口并选用 C 启动程序，单机编译批次相对每次新建命令行观察器节省 62.52 毫秒（12 轮配对中位数）。在两种架构的独立控制组中，编译消耗在父进程回收子进程前已经可见。调度收益仍待验证。

## 等待期间，本机还有工作吗？

[提示接口与研究设计](research/hints.md) · [编译与同机服务争用实验](benchmark/contention.md) · [原始数据](benchmark/contention-1.json)

任务可以声明正在等待本地子进程还是远程服务。常规运行时仅记录提示，独立实验可以使用提示进行对照。在单机 12 轮对照中，共享逻辑 CPU 时，服务尾延迟每轮都更高。观察器本身也增加了构建耗时。提示能否在相同资源预算下改善结果，仍待验证。

## 观察器可靠性复核

[对照实验](benchmark/reliability.md) · [原始数据](benchmark/reliability-1.json) · [部署说明](deploy/README.md)

观察模式遇到过长记录会拒绝该行并恢复解析。目标进程退出后，在限定字节数内补读已到达的事件，不再调整资源。本机压力测试中，24 组各 32 条的突发消息从收到 26 条改善到收到 768 条。该结果不代表生产环境零丢失。

```sh
python3 runtime.py --backend observe --event-log run.jsonl -- python3 demo_runtime.py
```

日志路径必须是新文件。该模式保留业务的标准输出与错误流。终态 usage 单独记录回收时的资源用量，stream 报告实际读到的记录和排空状态。

## 工程设计笔记 05

[使用进程文件描述符观察子进程退出](research/kernel-boundary.zh-CN.md) · [英文摘要](research/kernel-boundary.md) · [退出与启动实验](benchmark/exit-watch.md) · [原始记录](benchmark/exit-watch-1.json)

将直接子进程退出、资源域清空和业务验收分开。监督程序优先监听进程文件描述符，保留周期检查回退。该改动针对额外写端导致的退出观测延迟。

## 工程设计笔记 04

[C 测试任务的链接方式、体积约束与回放](research/capability-delivery.zh-CN.md) · [英文摘要](research/capability-delivery.md) · [运行与复现](benchmark/delivery.md) · [原始数据](benchmark/delivery-1.json)

同一份任务声明在两种链接方式下均通过测试。收紧单文件体积上限后，只有动态链接方案符合要求。原型支持锁定回放和执行前拒绝。

## 工程设计笔记 03

[四种观察包的模块组合与启动成本](research/composable-os.zh-CN.md) · [英文摘要](research/composable-os.md) · [实验数据](benchmark/composition.md) · [构建配置](deploy/profiles)

四种观察包共用同一生命周期核心。构建时选择采集器，启动时核对必需能力。当前只验证了 Linux 用户态观察组件的组合。

## 研究工作论文 02

[面向智能任务的执行状态与资源归属模型](research/execution-state.zh-CN.md) · [英文摘要](research/execution-state.md) · [实验与核算工具](benchmark/windows.md)

比较子进程回收前的三种 CPU 计量路径，验证共享线程上按任务切片核算的边界。

## 研究工作论文 01

[从资源中心化到任务中心化的操作系统架构演进](research/task-centric-os.zh-CN.md) · [英文摘要](research/task-centric-os.md) · [实验复现](benchmark/accounting.md)

一项小型 C 编译与测试中，已回收子进程占协调进程自身与已回收子进程合计 CPU 时间的中位比例为 97.345%。这揭示了单进程计量的边界。能否改善调度仍待验证。

## 研究与工程如何配合

| 研究问题 | 工程实现 | 判定依据 |
|---|---|---|
| 阶段信息比现有系统指标多提供了什么？ | 先只记录阶段和进程采样，再对比仅用系统指标的预测 | 跨工作负载的预测误差、标签延迟和缺失率 |
| 阶段信息能改变调度结果吗？ | 对比直接运行、只观测与主线程亲和性调整 | 按时成功率、任务耗时、同机邻居影响 |
| 何时可以部署？ | 按版本构建、隔离验证、故障注入、小流量验证 | 故障能恢复、回退可演练、收益可重复 |

当前处于 v0.3.0 后的开发阶段。项目运行在 Linux 用户态。内核调度扩展尚未加载验证。第一轮只覆盖短合成任务，尚未验证真实智能体、多租户或鲲鹏环境。

## 第一次实验

24 组随机顺序对照中，只观测相对直接运行的配对耗时中位差为 **+51.51 毫秒**。启用亲和性控制相对只观测有 12 组更快、12 组更慢。短任务优先研究启动和退出成本。原始数据和测量边界见[实验协议](benchmark/README.md)。

## 本地验证

在隔离的 Linux 测试环境中以普通用户运行。已验证 Python 3.12，完整检查还需 Make 和 C11 编译器。

```sh
python3 deploy/build.py observe.pyz
python3 -I observe.pyz -- python3 demo_runtime.py
make check
```

观察包只记录事件，不写 CPU 控制项。源码入口 runtime.py 保留旧版默认亲和性行为。省略 `--backend` 时会在 stderr 提示；仅需遥测时使用 `--backend observe`。完整检查会调整测试子进程的亲和性。只运行可信命令。

欢迎提交[独立复现、反例和工程改进](CONTRIBUTING.md)。引用请注明[具体提交](CITATION.cff)。除 kernel/axiom.bpf.c 保留 GPL-2.0 外，其余项目代码与文档沿用 MIT。

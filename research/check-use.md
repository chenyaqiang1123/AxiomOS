# 验证通过后，使用时还有效吗？

[事前协议](https://github.com/chenyaqiang1123/AxiomOS/blob/15fea4174e1239e348a4a82654b95aa16e7b86bd/benchmark/check-use-plan.md) · [测量实现](https://github.com/chenyaqiang1123/AxiomOS/blob/76b65cc89db3d5098b983e62ed0da73f87163f98/benchmark/check_use.py) · [首轮未决与第二次执行协议](https://github.com/chenyaqiang1123/AxiomOS/blob/743fefab9a5b4e88fac9d394f370338b0705c6bc/benchmark/check-use-recovery.md) · [160 条记录](../benchmark/check-use-results.jsonl) · [回归](../test_check_use.py)

**结论**　当调用者要求在读取时仍是原代对象并仍有访问权时，复查可以缩小错误窗口，无法消除复查后的写入。保持读快照能保留旧值，引用保护能推迟换代，两者都不能单独确保权限仍然有效。在同一事务域且代号可靠的有限构造中，读取时同时检查代号和权限满足了判据。

**English summary.** A second check leaves a gap. A snapshot preserves the earlier value. Pinning delays cooperating writers but allows revocation. A conditional read passed the in-scope cases and failed on generation reuse. The first attempt was inconclusive. Only the second, separately specified execution contributed evidence.

## 实际执行及失败记录

独立于 [#21 的静态分片实验](https://github.com/chenyaqiang1123/AxiomOS/pull/21)，本次实际执行环境记录为 Linux x86-64、Python 3.12.16、SQLite 3.55.0；仓库未附完整环境清单或原始版本命令输出。三个真实连接分别负责读、写及在使用前观察已提交的内容、实例、代号、权限和位置。观察者按内容 A、实例 1 和授权确定真值，未用代号相等充当真值。回归从调度表另行编码期望的已提交状态及标签；归档重放只证明确定性和归档一致性，不是独立预言机。读写交错由单进程确定性安排，无真实跨机服务、异步调度采样或延迟测量。本 PR 的 `check (ubuntu-24.04)` 与 `check (ubuntu-24.04-arm)` 结果在仓库归档中未见，待 CI 核实。

第一次执行在写入时 I/O 失败，0 行，按约定未决。独立小表复现了 `ulimit -f 1024` 的 1 MiB 文件上限也限制 SQLite WAL，因而不能把它施加于包含数据库的进程。第二次执行前单独提交输出限制修正：取消进程级 `ulimit -f`，改由 wrapper 在发布前检查结果不超过 1 MiB；数据库和日志留在临时目录，保持原实验内核、场景与判据。输出为 38,103 字节。下表仅使用第二次记录，未拼接两次结果。

## 逐条件判定

每种路径 7 个范围内事件 × 4 个写入时点。错误交付列的分母是实际不可用请求，误拒列的分母是实际可用请求。缺行指使用时观察者查无记录。撤权交付计入错误，不另行相加。延迟写入是事件次数。未复查的策略也保留两个中间时点，计数不是独立随机样本或实际错误概率。

“错误交付”采用严格的当前有效性契约，不等于内容损坏：验证一次的 6 次中 4 次仍交付 A（另 2 次为 B）；使用前再查的 3 次中 2 次为 A；快照的 8/8 和引用保护的 2/2 均交付 A。A 仍可能属于新实例、已删除对象的旧快照或已撤权对象，因此仍按本判据计错。

| 读取方式 | 错误交付 | 误拒 | 缺行 | 撤权后交付 | 写入推迟 |
|---|---:|---:|---:|---:|---:|
| 验证一次 | 6/12 | 0/16 | 3 | 2 | 0 |
| 使用前再查一次 | 3/12 | 0/16 | 3 | 1 | 0 |
| 保持验证时的快照 | 8/12 | 0/16 | 3 | 2 | 0 |
| 引用保护 | 2/6 | 0/22 | 1 | 2 | 8 |
| 使用时条件读取 | 0/12 | 0/16 | 3 | 0 | 0 |

1. 条件读取在范围内通过。它在读取语句中检查代号和权限。该结论只到读取这一步为止。
2. 二次检查能挡住复查前换绑。复查后换绑、重建或撤权仍会交付错误值。其中重建时字节仍是 A，实例从 1 变为 2。持有快照还会在删除后读到 A。若业务只需要历史快照，删除后读旧值可以符合契约，本表采用更严格的当前有效性要求。
3. 引用保护将 8 次中途写入推迟到引用释放后，其中 2 次是保持身份的迁移。6 次原本会使对象不可用的写入被推迟，因此 2/6 的分母是推迟这 6 次写入后剩下的 6 个不可用请求，工作量已经改变，不能与验证一次的 6/12 直接比较。授权撤销不等待引用，仍有 2 个反例。所有延迟写入最终都成功，未模拟写者不配合、进程崩溃或长期占用。
4. **越界反例单列。** 换绑为 B 却保留代号 7 时，条件读取对 3 个使用前变更均误认。另 1 个使用后变更不影响本次读取。一次检查、复查、读快照也均误认 3 次。引用保护推迟中间 2 个变更，仍误认验证前发生的 1 次。四个时点不能解释为四个无效请求。

## 厂商工程实践与迁移条件

以下公开设计在 2026 年 12 月 21 日核对，不是本项目的实验输入或厂商性能数据。

| 场景 | 公开机制 | 本实验提出的核验问题 |
|---|---|---|
| 训练 | [Google GKE 多层检查点](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/machine-learning/training/multi-tier-checkpointing)默认选择可恢复的完整版本，优先集群内备份。 | 选定版本到最后一片被读取期间，清理器能否撤掉该版本？本次仅测单槽，不能推导多片一致性。 |
| 推理 | [vLLM 前缀缓存](https://docs.vllm.ai/en/latest/design/prefix_caching/)对复用块增加引用并移出空闲队列，避免分配时被淘汰。 | 对象生命期和授权生命期要分别核对。引用保护是机制类比，未测试 vLLM 并发缺陷或 GPU 执行。 |
| Agent | [Anthropic 记忆工具](https://platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool)由应用执行请求的文件操作并返回结果。 | 若应用先授权、稍后执行，应明确在何时核验权限和文件版本。文件读取成功不能证明跨服务写入恰好执行一次。 |

条件读取的 0/12 依赖身份代号单调推进，且对象、代号与授权位于同一事务域；越界的代号复用反例说明任一前提失效时不能沿用该结论。若消费动作发生在数据库读取之后，外部服务需要在执行点另行校验或提供相应事务语义。此处没有测试租约过期、分布式一致性、实际身份认证、写入饥饿或厂商部署，不建议更改默认策略。

## 复核

在仓库根目录使用 Bash，回归数据不计为新样本。

以下资源限制复现 Linux 上的第二次执行取舍：保留 512 MiB 地址空间限制，不再设置会同时限制 SQLite WAL 的 `ulimit -f`，结果大小由 capture wrapper 检查。Bash 在 macOS 上不提供 `ulimit -v`，因此该命令不能原样在 macOS 执行；应在 Linux/Bash 环境运行（macOS 本地仅运行末行回归，不能声称复现同一资源边界）。

```bash
set -eu
work=$(mktemp -d)
trap 'rm -f -- "$work/rows"; rmdir -- "$work"' EXIT
(ulimit -v 524288 && timeout 60s python3 -m benchmark.check_use_capture "$work/rows")
cmp "$work/rows" benchmark/check-use-results.jsonl
python3 -m unittest -v test_check_use
```

## 独立评审修订

独立评审已完成；本次已回应其 P0 文档、测试证明力与环境溯源意见（完整环境清单与双架构 CI 结果仍待补，见上）。AI 辅助记录与自检保留，评审不替代仓库 CI。

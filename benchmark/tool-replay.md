# 智能体再次构建时，复用能否抵消容器恢复成本？

在两台追加测试机上，保持本地 Docker 引擎连接比逐次启动客户端节省约三分之一到四成的平均响应时间。但即使采用长连接，暂停后复用一个目标文件仍比常驻重编译平均慢 4.15 和 7.03 毫秒。**判断是否保留执行状态，需要分别估算产物有效的概率、有效时能省下的工作量和恢复开销。** 仅看工具再次出现的频率会遗漏后两项，也会高估第一项。

**English summary.** Only 47 of 195 native-tool returns repeated the previous command batch verbatim. A fixed local C workload followed the observed order. A persistent control connection reduced mean response time relative to a fresh Docker client on both hosts. Pausing and caching one object still lost to rebuilding in a running container. Original task completion time and idle resource savings remain unknown.

## 公开轨迹中能观察到什么

本实验沿用归档时的标签及其首行 heredoc 规则。复核原 88 个会话使用 [历史解析器](agent_trace_v1.py)，新分析使用[修正后的解析器](agent_trace.py)。两种口径的差异见[敏感性分析](agent-sensitivity.md)。下表保留原始分母。

从 [SWE-bench Multilingual 三次提交](https://github.com/SWE-bench/experiments/tree/40f164d5b8f1d249bf95a6df8b74b577fd8e519d/evaluation/multilingual)的 864 个会话中，选取全部 88 个有原生工具标签 C 的会话。沿用[先前归档](https://github.com/chenyaqiang1123/AxiomOS/blob/a2ec9a78322a8fed73d539e5194a2077c0ccf00b/benchmark/agent-intent.md)和 [Gemini 轨迹版本](https://github.com/SWE-bench/20260902_mini-v2.4.6_gemini-3-5-flash/tree/8dcca98587e7f698753903e3b1747eb5dc013cb1/trajs)。88 份原始对象的摘要和动作序列均通过核对。C 包括配置、构建和测试，一个回合可以有多条命令。回访指同一会话中首次 C 之后的每个 C。

| 提交 | 会话 | C 回合 | 回访 | 与上次 C 命令批次相同 | 其中有中间编辑标签 | 其中回复相同¹ |
|---|---:|---:|---:|---:|---:|---:|
| Codex | 4 | 6 | 2 | 1 | 0 | 1 |
| Opus | 45 | 126 | 81 | 16 | 16 | 3 |
| Gemini | 39 | 151 | 112 | 30 | 1 | 5 |
| 合计 | 88 | 283 | 195 | 47 | 17 | 9 |

¹ 最后两列均以命令批次相同为条件。47 次都能比较紧随其后的可见文本，38 次不同。耗时、日志和截断均可能影响文本，相同文本也不能证明产物仍有效。不同提交涉及相同题目，不能据此排名。三个动作内的 87 次回访仅 6 次与上次命令相同。若搜索全部历史，195 次中有 68 次命令出现过。

## 如何将轨迹用于可校验的实验

只把会话内命令批次编号和编辑代数写成两个常量，放入本仓库 [C 测试](../kernel/test_policy.c)的预处理结果。每次 C 请求都真实编译汇编或复用上一项，并核对目标文件摘要。每台机器独立从头编译、链接并执行 32 个不同输入，每个通过五项断言。两轮共 7,924 次请求全部通过在线摘要检查，包含首次和多个策略的重复测量。归档保留参考摘要和计时，离线可重算命中和统计量，不能独立重验每次返回的二进制文件。

- stable 忽略编辑，单项缓存命中 47/195 次。edited 将两次 C 之间至少一个独立编辑标签 E 计作一次变更，命中 30/195 次。E 可能漏掉与构建同回合的修改，也可能与依赖无关。两种假设都无法推断上游工程的真实命中率。
- 每个策略从逻辑空缓存开始，回访前决定是否暂停。暂停后立即发起恢复。响应时间包含恢复、工具往返和产物摘要，另列暂停耗时。每台机器单独配对，不跨轮次相减。均值按 195 次回访等权，保留慢请求。未执行任何外部命令或补丁。
- 每个区间来自七个项目整组有放回重采样一万次，描述配对均差的波动。fmt 项目占 101 次，单台托管机无法估计机器间差异。逐项目剔除后，追加轮两项主要比较的方向均保持不变。

## 第一轮 · 逐次启动 Docker 客户端

每项为同机平均响应时间，单位毫秒。暂停加缓存相对常驻重建未达到预先要求的至少 10% 改善及差值区间上界小于零。

| 主机与情景 | 常驻重建 | 常驻缓存 | 暂停重建 | 暂停缓存 | 暂停缓存减常驻重建及区间 |
|---|---:|---:|---:|---:|---:|
| x86-64 stable | 12.85 | 11.17 | 36.86 | 35.14 | +22.29 [17.62, 26.35] |
| Arm64 stable | 15.38 | 13.28 | 32.41 | 30.02 | +14.64 [11.90, 15.99] |
| x86-64 edited | 12.92 | 12.21 | 37.25 | 35.65 | +22.73 [17.90, 28.44] |
| Arm64 edited | 15.35 | 14.39 | 32.49 | 31.49 | +16.14 [13.42, 17.13] |

## 追加轮 · 在新机器上交叉比较两条控制路径

固定 edited，逐次启动客户端与保持宿主侧连接均调用同一引擎。下表均为毫秒，分列暂停与恢复，后两列只取带缓存的请求。

| 主机 | 控制方式 | 重建响应 | 缓存响应 | 其中恢复 | 另计暂停 |
|---|---|---:|---:|---:|---:|
| x86-64 | 常驻 | 9.90 | 9.28 | 0 | 0 |
| x86-64 | 命令行 | 23.90 | 23.31 | 13.42 | 20.40 |
| x86-64 | 长连接 | 14.66 | 14.06 | 4.49 | 11.09 |
| Arm64 | 常驻 | 17.21 | 16.05 | 0 | 0 |
| Arm64 | 命令行 | 37.81 | 36.23 | 19.77 | 20.65 |
| Arm64 | 长连接 | 25.33 | 24.23 | 7.90 | 9.09 |

| 预先指定的配对差值，毫秒 | x86-64 | Arm64 |
|---|---:|---:|
| 长连接缓存减命令行缓存 | −9.25 [−9.55, −9.14] | −12.00 [−12.21, −11.63] |
| 上项仅比较恢复段 | −8.93 [−9.22, −8.83] | −11.87 [−12.02, −11.58] |
| 长连接缓存减常驻重建 | +4.15 [2.46, 4.84] | +7.03 [4.25, 8.00] |
| 长连接缓存减长连接重建 | −0.61 [−2.25, 0.06] | −1.10 [−3.88, −0.05] |

控制路径优化达到预设门槛，分别减少 39.7% 和 33.1%。长连接仍包含本机通信和守护进程处理，未单独计时内核解冻。缓存抵消恢复代价的假设未过门槛。两机的常驻缓存均值虽略低于常驻重建，中位数却升高，不能推断普遍加速。

### 事后敏感性分析

以常驻重建作对照，长连接缓存命中时平均快 3.27 和 5.74 毫秒，未命中时平均慢 5.51 和 9.35 毫秒。若固定这两类成本，令命中收益为 H，未命中损失为 M，则持平要求命中率达到 M/(M+H)，约为 62.7% 和 61.9%。本次模拟只有 15.4%。改变构建规模、缓存策略或命中分布会改变 H 和 M，不能把这个推算值用于生产准入。

下一项可检验的问题是在真实依赖图上，按省下的编译时间加权是否优于按命中次数选取保留对象。应同时测量空闲时长、内存占用和请求尾延迟。本次未模拟思考间隔、回收、快照恢复、其他工具或完整解题流程，无法判断暂停的资源价值。

## 复核入口

| 阶段 | 测量前提交 | 执行记录 | 离线汇总 |
|---|---|---|---|
| 命令归约 | [方案](https://github.com/chenyaqiang1123/AxiomOS/blob/de6fe3983ac9ae1126ba18926df816f287f7cb11/benchmark/agent-repeat-plan.md) | [三个提交](https://github.com/chenyaqiang1123/AxiomOS/actions/runs/50707068657) | [计数](native-summary.json) |
| 首轮 | [方案](https://github.com/chenyaqiang1123/AxiomOS/blob/77aebe222075399a4d456dfd12bb31d5efd037f7/benchmark/agent-replay-plan.md) | [双架构](https://github.com/chenyaqiang1123/AxiomOS/actions/runs/50707492209) | [x86-64](tool-cli-results-x86_64.json) · [Arm64](tool-cli-results-aarch64.json) |
| 追加轮 | [方案](https://github.com/chenyaqiang1123/AxiomOS/blob/e9566f97b6b0b9856e8f5e6f3499eea80a40e443/benchmark/agent-api-plan.md) | [双架构](https://github.com/chenyaqiang1123/AxiomOS/actions/runs/50707788324) | [x86-64](tool-api-results-x86_64.json) · [Arm64](tool-api-results-aarch64.json) |

在仓库根目录离线复算，无须 Docker 或外网。

```sh
python3 -m benchmark.native_pairs
python3 -m benchmark.tool_results
python3 -m unittest -v test_agent_replay
```

`native-*.jsonl` 记录会话内的相等关系。`tool-{cli,api}-1-{架构}-{1..4}.json` 的每条记录为试次序号和请求列表，每个请求依次为暂停、恢复、工具往返的微秒数和命中位。用[回放代码](agent_replay.py)中的固定调度顺序还原配对。[统计脚本](tool_results.py)另报包含首次、计入暂停、分提交、项目等权和逐项剔除结果。

重新采样请在本地 Docker 引擎的独立 Linux 测试机上，使用 GCC、GNU 汇编器及预装的系统工具，参照[测量工作流](../.github/workflows/agent-replay.yml)运行。套接字只供宿主使用。重新核对公开数据需要网络，参照[归约工作流](../.github/workflows/agent-repeat.yml)。原始对象缺失或摘要变化时应停止归约。

AI 辅助实现、分析与自查。独立复核待进行。

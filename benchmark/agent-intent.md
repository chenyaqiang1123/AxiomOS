# 编码智能体的当前动作能预测下一次构建吗？

> 以下表格保留原始解析结果。[评审后的配对复核](agent-sensitivity.md)修正了文档终止符后命令被忽略的问题，并区分窗口和去重回合。

**决策**　保留观测，不新增运行时接口。当前动作能在部分提交中改善概率预测，但按固定阈值判断是否会再用同组工具时，未看到稳定的误判减少。最稀疏的一组只有四个正例窗口，证据不足。

**English summary.** We scored 864 recorded sessions from three public mini-SWE-agent submissions on overlapping SWE-bench Multilingual tasks. Current command class sometimes improved held-out probability forecasts. Decision error did not reliably fall at equal costs. The primary gate failed. No cache, scheduler or agent interface changed.

[采集前方案](https://github.com/chenyaqiang1123/AxiomOS/blob/c1f9a0e8c1cb78266f1a9c8c78632fbdbdf5d4fc/benchmark/agent-intent-plan.md) · [首轮采集](https://github.com/chenyaqiang1123/AxiomOS/actions/runs/50638330432) · [首轮归档与追加方案](https://github.com/chenyaqiang1123/AxiomOS/blob/8aba73bc33f7ec8479e321fb309fa8e0c5c2ed71/benchmark/agent-intent-plan.md) · [三组采集](https://github.com/chenyaqiang1123/AxiomOS/actions/runs/50638662560)

## 1　预测对象

[前一轮编译试验](https://github.com/chenyaqiang1123/AxiomOS/pull/7)发现，同样的历史可以通向不同的后续任务。本轮只问当前命令比已有历史多透露了多少信息。假设上次调用了 make，随后提交一条编辑命令。读到编辑命令但尚未执行时，预测接下来三个动作回合会不会再请求同组工具。编辑本身不算一次回访。只预测调用，未验证目标文件是否仍有效。前一轮的约 55% 收支平衡点对应另一种动作和时间窗口，不能移用。

材料来自 [SWE-bench 公开索引](https://github.com/SWE-bench/experiments/tree/40f164d5b8f1d249bf95a6df8b74b577fd8e519d/evaluation/multilingual)。使用 [Codex](https://github.com/SWE-bench/experiments/tree/40f164d5b8f1d249bf95a6df8b74b577fd8e519d/evaluation/multilingual/20260220_mini-v2.0.0_gpt-5-2-codex)、[Opus](https://github.com/SWE-bench/experiments/tree/40f164d5b8f1d249bf95a6df8b74b577fd8e519d/evaluation/multilingual/20260213_mini-v2.0.0a0_claude-4-6-opus) 两次提交，以及事后指定的 [Gemini 复核组](https://github.com/SWE-bench/20260902_mini-v2.4.6_gemini-3-5-flash/tree/8dcca98587e7f698753903e3b1747eb5dc013cb1/trajs)。名称标识提交目录。首两组为同一批 300 题，第三组覆盖其中 264 题，不作模型能力排名。

| 提交 | 读入会话 | 动作回合 | 有效会话 | 有效项目 | 判断次数 | 三步内正例窗口 |
|---|---:|---:|---:|---:|---:|---:|
| Codex | 300 | 11,453 | 10 | 7 | 125 | 4 |
| Opus | 300 | 8,656 | 200 | 35 | 2,101 | 561 |
| Gemini，追加 | 264 | 13,600 | 260 | 37 | 8,015 | 1,902 |

每个包含工具动作的助手回合算一步。多条命令合并。仅在已识别到单一工具组，且当前是编辑、查看或其他命令时判断。六组规则包括原生工具、Rust、Go、Java、前端及部分测试工具。历史特征为上次工具组、间隔、次数及上一回合类别。联合模型加入当前命令类别。滞后对照用上一次有效提示替换当前类别。未使用输出、解题结果、剩余长度或当前回合之后的信息作输入。这是可从命令推断的代理信息，未使用智能体显式申报的计划。

## 2　增加信息的实际效果

每次留出一个完整项目，其余项目按回合计数拟合。先对会话内的判断取平均，再对项目内的会话取平均，最后对项目等权。Brier 分数是概率预测的均方误差，越小越好。下表差值为联合减历史，方括号为按项目配对重采样 10000 次的描述性 95% 区间。训练折有重叠，区间未包含重新训练、工具识别误差和换题影响。

| 提交 | 历史 | 当前动作 | 历史加动作 | 滞后对照 | 分数差与区间 |
|---|---:|---:|---:|---:|---:|
| Codex | .03021 | .03027 | .03061 | .03052 | +.00041 [−.00015, +.00144] |
| Opus | .16709 | .16781 | .16176 | .16662 | −.00533 [−.00999, −.00017] |
| Gemini，追加 | .18933 | .19197 | .18582 | .19040 | −.00351 [−.00594, −.00113] |

首轮要求两组均至少覆盖十个有效项目，联合模型分数差区间上界低于零且优于滞后对照。Codex 组未满足，追加组不改变首轮判断。

### 如果只能做一次二选一的判断

预测概率至少 0.5 就判断会再用，同等对待误报与漏报。以下为加权错误率。总是判断不再用、误报漏报分解与错误率差区间为事后补充。表内差值为百分点。

| 提交 | 总判不再用 | 仅历史 | 历史加动作 | 错误率差与区间 |
|---|---:|---:|---:|---:|
| Codex | 2.86% | 2.86% | 2.86% | 0.00 [0, 0] |
| Opus | 22.65% | 20.77% | 20.73% | −0.04 [−0.74, +0.67] |
| Gemini，追加 | 25.85% | 26.02% | 26.35% | +0.33 [−0.04, +0.74] |

Gemini 组加入动作后，每一千次等权判断约少漏掉 7.7 次回访，同时多报 11.1 次回访。两项相抵，多错约 3.3 次，区间仍覆盖零。不能据此断定提示有害。只有当少一次漏报的收益足以覆盖额外误报和获取提示的成本时，改变决策才有价值。这是分类成本的分解，未测得实际节省毫秒数。

## 3　反例与数据质量

- **会话结尾。** 主分析把记录结束后的请求视为不存在。只取后续满三步的窗口重新拟合时，Opus 差值变为 +.00374，Gemini 为 −.00285。固定原模型只过滤测试窗口时，分别为 +.00551 和 −.00309。Opus 的改善依赖样本范围，无法据此分辨任务即将结束和真正的工具复用信号。剩余长度仅用于事后分层。
- **原生构建。** 只看最近为原生工具组的判断，三组分别覆盖 3、7、6 个项目，分数差分别为 +.00005、−.00678、+.00233，方向不一致。原生组包含配置和测试工具，无法据此推断 C 目标文件的命中率。
- **识别覆盖。** Codex 仅有 12 个单一工具回合。放宽到命令任意位置出现工具词，也只有 28 个会话匹配。宽松规则可能匹配注释及参数，仍会漏掉别名、脚本和未覆盖工具。Python 命令没有细分，不能把稀疏结果解释为从未执行构建。多命令回合数分别为 6、847、0，同样三步不代表同样的工作量或时间。
- **采集修订。** 初次公开目录列举失败，改按公开索引读取对象。第一版解析器只识别一种消息结构，修复后两组各 300 条。第三组初次有两个 three.js 文件名后缀重复，按固定目录更正，补齐全部 264 条。三组归档内没有缺失。首轮 600 条原 JSON 摘要和动作序列均经再次采集比对。

## 4　研究边界与复算

[AgentSysBench](https://arxiv.org/abs/2608.15127) 已研究智能体状态空闲与工具重复调用，[TraceLab](https://arxiv.org/abs/2606.30560) 研究编码智能体的工作负载。本轮只检验当前动作对跨项目回访预测的增量，不主张首次发现工具重复。下一轮应对同一任务记录真实构建键、结果有效性、恢复与重算开销，并同时提供命令可见基线和额外的事前意图声明。若操作系统已可观察到相同信息，就没有证据为此新增接口。需再测任务完成时间、内存和同机服务尾延迟。

[归约程序](agent_trace.py) · [分析程序](agent_intent.py) · [首轮结果](agent-intent-results.json) · [追加结果](agent-intent-extension.json) · [测试](../test_agent_intent.py) · [采集工作流](../.github/workflows/agent-intent.yml)

| 派生数据 | 第一部分 | 第二部分 |
|---|---|---|
| Codex | [1](agent-codex-1.jsonl) | [2](agent-codex-2.jsonl) |
| Opus | [1](agent-opus-1.jsonl) | [2](agent-opus-2.jsonl) |
| Gemini | [1](agent-gemini-1.jsonl) | [2](agent-gemini-2.jsonl) |

每行按顺序记录公开题号、原始 JSON 的 SHA-256 摘要、动作序列，以及多命令、宽松工具词、命令包装、Python 的回合计数。两部分按题号排序切分，交叉验证按项目划分。动作编码见[方案](agent-intent-plan.md)。不保存原始对话、指令、工具输出或代码。离线复算在仓库根目录运行以下命令。

```sh
python3 -m unittest test_agent_intent -v
python3 -m benchmark.agent_intent
python3 -m benchmark.agent_intent --extension
```

联网重采可分别运行 `python3 -m benchmark.agent_trace codex`、`opus`、`gemini` 三种参数。当前采集器逐条绑定历史记录，比较输出中的 DELTA 与 PAIRED 行。原始对象若发生变化应保存为新一轮。常规合并检查只用已归档的标签。代码与分析由 AI 协助完成，待独立评审。

# 拆开测量观察器启动成本

[实验脚本](launch_cost.py) · [短任务原始数据](launch-cost-1.json) · [编译原始数据](build-cost-1.json) · [接入与回退](../deploy/README.md) · [启动程序源码](../native/gate.c)

**结论**　对已经运行的 Python 调用方，优先复用解释器。仍需在执行前完成进程监视和初始采样时，可以再选择 C 启动程序。两项变更均可单独使用，默认命令行保持兼容。

## 端到端时间

每行展示各组耗时中位数，单位毫秒。短任务 32 轮，每轮各组完成 32 次约 1 毫秒的休眠。编译 12 轮，每轮各组各完成 5 次真实 C 编译和测试，合计 420 次。每轮独立打乱七组顺序，预热各一次后才计时。

| 记录键 | 路径 | 短任务 | 五次编译与测试 |
|---|---|---:|---:|
| direct | 直接运行，无观察 | 47.4043 | 398.5193 |
| idle | 复用调用进程，只记录起止 | 58.0012 | 411.4054 |
| events | 增加阶段事件，关闭采样 | 58.1580 | 414.6529 |
| sampled | 复用调用进程，上报并采样，Python 启动程序 | 58.1592 | 407.1588 |
| native | 复用调用进程，上报并采样，C 启动程序 | 48.7299 | 404.4698 |
| cli | 每次新建命令行观察器，Python 启动程序 | 111.8290 | 462.0018 |
| cli_native | 每次新建命令行观察器，C 启动程序 | 101.8182 | 454.1249 |

## 同轮配对结果

先在同一轮相减，再取中位数。括号内为差值大于零的轮数。不同列为两次单独实验，各行中位数不能直接相加。

| 考察的变化 | 差值方向 | 短任务，毫秒 | 编译，毫秒 |
|---|---|---:|---:|
| 每次启动独立命令行的额外时间 | cli − sampled | 53.1668（32/32） | 60.9524（12/12） |
| 命令行换用 C 启动程序节省的时间 | cli − cli_native | 9.8571（30/32） | 13.1553（11/12） |
| 已有进程换用 C 启动程序节省的时间 | sampled − native | 9.3199（32/32） | 2.6777（9/12） |
| 两项变更合计节省的时间 | cli − native | 62.6673（32/32） | 62.5207（12/12） |
| 两项变更后相对直接运行的额外时间 | native − direct | 1.0419（27/32） | 5.4091（9/12） |
| 加入阶段消息的额外时间 | events − idle | 0.1560（16/32） | −0.1777（6/12） |
| 加入采样的额外时间 | sampled − events | −0.0240（16/32） | −7.9074（3/12） |

独立命令行包含创建进程、解释器、模块加载、参数处理及退出成本。应用已经有 Python 进程时，才可以省去重复启动。独立命令行用户只更换启动程序，收益较小。负差值不能证明采样带来加速。观察与业务执行可重叠，墙钟时间无法量出额外 CPU 消耗。实验没有分离每次系统调用的开销，也不能直接解释历史试验的全部差值。

短任务每组共发送 1024 条阶段消息（仅限开启上报的组）。native 组收到其中一条时已确认子进程退出，保留事件并跳过该次采样，得到 1023 次运行期采样。编译每组发送 120 条的各组全部收到，未标记迟到。事件完整和采样及时应分开验收。

## 复现

从可信代码根目录以普通用户运行。需要可执行的临时目录，脚本会临时编译启动程序。参考环境为 Linux 6.18.64 x86-64、Python 3.12.16 和 GCC 14.2.0。

```sh
python3 -m unittest test_launch_cost -v
python3 -m benchmark.launch_cost --blocks 32 --seed 42 > local-launch.json
python3 -m benchmark.launch_cost --build --blocks 12 --seed 42 > local-build.json
```

计时从命令或接口调用前开始，到退出并关闭日志结束。日志校验、删除及启动程序的构建均在计时之外。采集纳秒级单调时钟值。短任务直接写入固定阶段消息，编译任务沿用[争用实验](contention.md)中的编译与测试循环，关闭同机请求服务，未固定 CPU。不要将不同实验的耗时直接相减。未验证跨机性能、长期运行或资源调度效果。

**English summary.** On one x86-64 host, embedding observation in an existing Python process and using a native pre-exec gate reduced paired median elapsed time by 62.67 ms for short jobs and 62.52 ms for a five-build batch versus the original observation CLI. Both remained slower in median paired comparisons with direct execution. The gate alone had a smaller effect.

# 本地编译与请求服务的 CPU 争用预实验

[原始记录](contention-1.json) · [驱动程序](contention.py) · [数据校验](../test_contention.py) · [研究设计](../research/hints.md)

**问题**　同一台机器上，编译与延迟敏感服务共享一个逻辑 CPU，能否测出服务尾延迟变化？在启动编译任务时加上观察器又要付出多少成本？

## 单机结果

Linux 6.18.64，x86-64，Python 3.12.16，GCC 14.2.0。表中时间均为毫秒。每轮每组取 100 个请求中第 99 小的延迟，再取 12 轮的中位数。每个构建批次包含 5 次编译与测试。

| 启动路径 | 编译与服务的逻辑 CPU | 服务 P99 的中位数 | 构建批次总耗时中位数 |
|---|---|---:|---:|
| 直接 | 相同 | 2.1632 | 413.2345 |
| 直接 | 不同 | 0.5750 | 405.6727 |
| 只观测 | 相同 | 4.1572 | 513.0885 |
| 只观测 | 不同 | 0.4841 | 473.0070 |

每轮先配对相减，再取中位数。共享逻辑 CPU 时，两条路径的服务 P99 均在 12 轮中全部升高。直接运行时中位差为 1.5619 毫秒，观察路径为 3.4784 毫秒。固定放置方式后，观察路径在两种放置下均连续 12 轮更慢，共享时每批多用 98.9556 毫秒，分开时多用 63.9037 毫秒。

这组负载可以测出争用，也暴露了接入成本。观察路径包含额外解释器、启动同步、采样、消息和日志。父进程使用带超时的等待，检测退出的延迟也计入总耗时。不能将全部差值归因于某个组件。

## 复现

在可信的隔离 Linux 环境中使用普通账号。需要至少三个可用逻辑 CPU、taskset、可执行临时目录和 C11 编译器。以下命令从仓库根目录运行。数据校验测试只复算归档记录，性能实验单独运行。

```sh
python3 -m unittest test_contention test_hints -v
python3 -m benchmark.contention --blocks 12 --seed 42 > local-contention.json
python3 -c 'import json; print(json.load(open("local-contention.json"))["summary"])'
```

- 选择允许集合中的前三个逻辑 CPU，本次为 0、1、2。服务固定在第一个，请求端在第三个，编译驱动及其子进程在第一个或第二个。由实验驱动固定位置，两组观察器均不写 CPU 控制项。
- 通过本机 Unix 套接字发送一个字节，服务计算固定 100000 字节的 SHA-256 并返回摘要，请求端校验每次结果。每次等待响应后休眠约 1 毫秒再发下一个请求。这个闭环会在拥塞时降低发送速率，未模拟固定到达率。
- 编译驱动发出就绪标记后反复编译 kernel/test_policy.c 并执行，核对原生 C 测试输出。观察组在等待编译器时声明本地子进程依赖，测试前发送 test。驱动核对事件顺序、依赖提示和无控制动作。若最后一个响应晚于编译循环终点则终止实验。整个窗口包含进程创建、等待和测试，不能假定编译器一直占用 CPU。
- 先预热 10 次请求和每组一个批次。随后每轮打乱四组顺序，共记录 48 个批次、240 次编译和 4800 次请求。记录中的时间单位是纳秒，组的排列顺序即运行顺序。保留失败日志，不将未完成批次计作成功。

## 结论边界

单机逻辑 CPU 编号无法确认物理核、超线程、宿主负载或跨机稳定性。分开放置允许两个任务使用更多逻辑 CPU。这里没有在同等预算上切换调度策略，没有远程等待对照，也未设置截止时间。每组每轮只有 100 个请求，尾部估计较粗。结果不能验证提示的预测价值、调度收益或生产服务目标。

**English summary.** Across 12 paired blocks the local service had higher p99 on a shared logical CPU in both launch modes. Observation increased median paired batch time by 98.96 ms on a shared CPU and 63.90 ms on separate CPUs. The arms differ in available parallelism. This calibration does not evaluate a hint-driven policy.

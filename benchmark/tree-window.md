# 编译任务的 CPU 时间何时可见？

[采样程序](tree_window.py) · [6 组原始记录](tree-window-1.json) · [双架构运行日志](https://github.com/chenyaqiang1123/AxiomOS/actions/runs/49055460840) · [数据校验](../test_tree_window.py)

父进程可能一直在等待，此时它启动的子进程正在消耗 CPU。若把子进程回收时增加的累计值计入当时的预测窗口，编译期间的负载会被漏掉，回收时又会出现虚假的负载尖峰。

## 结果

下表为每个平台三轮的中位数，单位为毫秒。第十次轮询发生在启动后约 102 毫秒。最后两列只看父进程的已回收子进程累计时间。

| 托管 Linux 环境 | 第十次轮询的组 CPU | 回收前的组 CPU | 回收前的父进程计数 | 回收后的父进程计数 |
|---|---:|---:|---:|---:|
| x86-64 | 74.073 | 138.719 | 0 | 130 |
| Arm64 | 93.991 | 180.023 | 0 | 170 |

6 轮中，组内 CPU 时间都在回收前增长，父进程的子进程计数直到回收后才增长。两个计数覆盖的进程范围、起点与精度不同，不能相加，也不能用两者的差值估算采样误差。两台机器来自不同托管环境，不作架构性能排名。

## 方法

1. 在独立的临时服务内用普通账号创建空子组。采集器留在外面。将准备好的驱动进程移入子组，读回成员后记录起点，再放行。每轮创建新组，不写 CPU 权重或配额。
2. 驱动派生一个工作进程。后者编译并执行 6 次原生 C 测试，校验输出。驱动用 waitid 的 WNOWAIT 标志确认工作进程已退出，暂缓回收。采集器每次等待约 10 毫秒后读取组的 cpu.stat 和驱动的进程统计。
3. 记录工作进程已退出但未回收的状态。放行驱动执行 waitpid，保持驱动存活并再次采样。最后让驱动退出，检查组内无进程并删除子组。两种架构共执行 36 次编译。
4. 记录顺序为相对时间（微秒）、组 usage_usec（微秒）、驱动自身 CPU（时钟滴答）、驱动已回收子进程 CPU（时钟滴答）、本次两次读取合计耗时（微秒）。时钟频率见 hz，本轮每滴答为 10 毫秒。两次读取并非原子操作。

## 复现边界

在已经委派给普通用户的独立 cgroup v2 服务中运行。需要可写子树、可用的 /proc、Python 3.12 和 C11 编译器。程序拒绝以 root 身份或在根控制组中执行。使用外部监督者限制总运行时间和清理残留任务。没有委派时仅能复算归档记录与运行握手测试。

```sh
python3 -m unittest test_tree_window -v
python3 -m benchmark.tree_window
```

[持续集成配置](../.github/workflows/linux.yml)仅在主分支推送时由系统服务管理器创建临时服务，实际采样与编译均使用运行器的普通账号。拉取请求运行普通测试。原始记录来自日志中 AXIOM_WINDOW 后的 JSON 对象，归档另含提交和运行编号。

这项实验验证了计数的可见顺序，尚无独立调度轨迹验证每个时间窗口的绝对准确性。短期预测仍需检查窗口错位、任务迁移和共享工作池。参见 [Linux 控制组文档](https://www.kernel.org/doc/html/latest/admin-guide/cgroup-v2.html) 和 [研究设计](../research/hints.md)。

**English summary.** All six runs showed group CPU accruing before the driver reaped its worker. The driver's waited-child counters advanced only after reaping. This verifies ordering under a controlled handshake. It does not establish per-window accuracy or scheduling benefit.

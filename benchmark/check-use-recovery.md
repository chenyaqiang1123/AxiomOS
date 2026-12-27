# 启动记录与第二次执行协议

## 第一次执行，未决

[原方案](check-use-plan.md)对应[测量实现 76b65cc](https://github.com/chenyaqiang1123/AxiomOS/blob/76b65cc89db3d5098b983e62ed0da73f87163f98/benchmark/check_use.py)。Linux x86-64，Python 3.12.16，SQLite 3.55.0。命令在 Bash 子进程内设置 ulimit -v 524288、ulimit -f 1024 后执行 timeout 60s python3 -m benchmark.check_use。退出码 1。输出 0 字节，0 行。未把可能完成的内部操作算成样本，无法从这次输出恢复停止序号。未改变初始判据。

上述版本是实际执行记录；仓库未附完整环境清单或原始版本命令输出，也未见本 PR 的 x86-64/Arm64 双架构 CI 结果，待 CI 核实。`ulimit -v` 是 Linux/Bash 的地址空间限制，macOS Bash 不提供该选项，不能在 macOS 原样复现。

```text
check_use.py:136  rows = list(run())
check_use.py:132  yield trial(*conns, method, event, cut)
check_use.py:83   reset(writer)
check_use.py:40   writer.commit()
sqlite3.OperationalError: disk I/O error
```

独立诊断只创建一个整数表，每事务删除旧行、插入一个整数并提交。在相同限制下第 253 次提交报 SQLITE_IOERR_WRITE，此时日志大小为 1,048,576 字节，主库 4,096 字节。Bash 文件限制同时作用于预写日志。原报错未记录扩展错误码，因此这是可复现的环境解释。

## 第二次执行前冻结

只允许一次独立的修正执行。五条策略、八个事件、四个时点、顺序、判据、代码、60 秒、512 MiB 地址空间和 1 MiB 结果上限不变。取消会连带限制 SQLite WAL 的进程级 `ulimit -f`；改由 wrapper 汇集同一个 run() 的记录，在排他创建结果文件前检查行数与 1 MiB 大小上限，日志和数据库留在临时目录自动清理。失败同样记为未决并停止，不再试跑。禁止把第一轮计入分母或称为成功。回归不增加样本。

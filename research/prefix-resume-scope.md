# Prefix-resume 与 validity-contract 的范围评估

## 结论

`prefix-resume` 的 312 条判定**不属于**当前 validity-contract C1–C17 的范围，也不纳入
`validity-audit`。本评估不新增 checks；现有 303 checks 保持不变。它应保留为独立研究线，
保留自身反例、成本模型和适用边界；本文未重跑实验、未改代码或归档。

| 问题 | prefix-resume 研究对象 | C1–C17 / validity-audit 对象 | 判断 |
|---|---|---|---|
| 真值 | resume 后目录内容、前缀与目录可用性 | U/U2 消费点的对象身份、授权、撤销与当前有效性 | 契约映射不匹配 |
| 机制 | 请求身份、四分片代号、全量或后段读取 | 原子授权读取、撤销屏障、合作 pin、释放和消费重验 | 不属于 |
| 成本 | 目录字节模型和 SQL 查询次数 | wrong/误拒、等待、泄漏、释放和 starvation 的归档代数 | 不纳入 audit |
| 证据集合 | `prefix-resume` 312 行独立归档 | #22–#25、#28、#30、#35、#38、#46、#49 | 保持分离 |

## 证据与保留结论

原归档为 312 行、69,438 bytes，SHA-256
`fcb01952b8a87636c9f41fbaf543f165c8e88d68e0005da9e9870ccd53a8d3e7`
（`research/prefix-resume.md:45-53`；`benchmark/prefix-resume-results.jsonl`）。它比较全量批读、
只信旧父身份、当前前缀身份校验和四分片代号校验，而非授权或撤销协议。

独立研究线必须继续披露这些结果：

- 代号路径范围内 42 个无效样本全部回退全读，跳读路径内无效样本为 0，因而不能用原证据证明
  “无效请求在跳读时也安全”（`research/prefix-review.md:5-15`）。
- 删除首块后复用原代号时，所有捷径路径越界误认 6/6；即使修复分片结构检查，代号合法但复用的
  6/6 反例仍保留（`research/prefix-resume.md:21-28`；`research/prefix-review.md:42-44`）。
- 代号校验使查询次数从 4 增至 8；字节减少来自每位置/身份 8 bytes、每分片代号 8 bytes 等逻辑
  模型假设。测量没有覆盖真实线路流量、时延或吞吐，因此没有生产提速结论
  （`research/prefix-resume.md:30-43`）。

## 为什么不并入 C1–C17

validity-contract 明确综合 #22–#25、#28、#35、#38、#46、#49 九份报告，讨论授权、复用、撤销、
pin、U/U2 消费点有效性及 TOCTOU（`research/validity-contract.md:5-13`）。其中 C4 的“代号”服务于对象复合身份与
授权守卫，并以同事务域、单调且不复用为前提；它不自动把任何采用 generation 的目录优化纳入
契约（`research/validity-contract.md:124-130`）。Prefix-resume 的分片代号用于判断 resume 时能否
省略目录前缀读取，真值、失败模式和成本单位都不同。仅凭术语相似强行纳入会稀释 C1–C17 的
授权/消费语义，也会把目录优化误写成当前有效性保证。

`validity-audit` 的固定范围是 #22–#25、consume-revalidation #28、pin-authority #30、
pin-revalidate #35、pin-revalidate-faults #38、pin-revalidate-recovery #46、
pin-revalidate-recovery-faults #49（A28）；它只读核对
这些归档的字段代数、schema、分层分母、bytes 与 SHA，不生成样本或调用 SQLite
（`research/validity-audit.md:5-10`）。当前结果为 303 = 249 PASS / 54 NOT_CHECKABLE / 0 FAIL
（`research/validity-audit.md:172-176`）。因此不修改审计范围，不给 312 行新增 check，
也不改变 303 checks。

## 后续边界

若未来需要审计 prefix-resume，应先为目录完整性、分片归属、代号结构/复用、fallback 与查询成本
制定独立契约评审，再使用独立工具核对其 312 行归档及后验反例；不应混入现有
`validity-audit`。这既保留 prefix-resume 自身的负结果，也避免 audit PASS 被误解为目录恢复或
生产提速验证。本范围评估只阅读现有文件：未重跑、未追加样本、未改代码。

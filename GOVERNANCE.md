# AxiomOS 版本与合入规则

[贡献指南](CONTRIBUTING.md) · [版本清单](releases/baselines.json) · [变更记录](CHANGELOG.md) · [下一版本](releases/0.4-plan.md)

## 分支与合入

- main 用于下一版本集成。release/X.Y 是已切出的维护线，仅接收缺陷修复、安全修复、必要的兼容性与验证改动。当前维护线为 release/0.3。尚未承诺长期支持期限。
- 从目标分支创建 feature/*、fix/*、hotfix/*、research/* 或 chore/* 短期分支。维护修复通过单独的合并请求回移，记录上游提交与适用性。不要把主线整体合并到旧版。
- 所有改动经 PR（合并请求）进入主线和维护线。禁止直接推送、强推、删除受保护分支。合入前更新到最新目标分支，确保两项检查 `check (ubuntu-24.04)` 与 `check (ubuntu-24.04-arm)` 成功，解决评审讨论并确认待合入的提交未改变。
- 单维护者阶段允许自审后合入，记录实际验证，不把自动检查称为独立评审。增加第二位维护者后再要求独立批准。涉及接口、调度策略、资源边界或发布权限的改动需要设计依据、负面用例和回退路径。AI 生成的改动适用相同要求。
- 维护者负责确认范围、证据、许可与回退。研究者负责记录假设、实验版本、环境、原始结果和反例。正式发布前指定发布负责人，并将检查结果与剩余风险记入发布说明。
- 仓库管理员应为默认分支与 release/* 配置上述要求。标签应限制更新、强推和删除，保留新建能力。实际强制范围以 [GitHub 规则](https://github.com/chenyaqiang1123/AxiomOS/rules) 为准。规则尚未启用时仍按本流程操作。

## 工程发布与学术快照

工程版本使用 vX.Y.Z，可加 -alpha.N、-beta.N 或 -rc.N。修复版本只提升补丁号。版本冻结时切出 release/X.Y，在有明确维护责任后延续。零主版本仍处于实验期，不提供生产兼容承诺。

学术标签使用 research/wpNN-vX.Y。每次引用同时注明标签、完整提交、实验协议和数据路径。历史工作论文为研究快照，未经同行评审。修订产生新标签，保留负结果。作者确认与外部归档单独处理。当前没有 DOI。

| 标签 | 固定提交 | 用途 |
|---|---|---|
| `v0.3.0` | [a48da39](https://github.com/chenyaqiang1123/AxiomOS/tree/a48da39bd3580507e2a03f333217a91947d823ef) | 首个公开源码基线 |
| `research/wp01-v1.0` | [6d37f92](https://github.com/chenyaqiang1123/AxiomOS/tree/6d37f926a6c41eb87fbffa6a16e1655c244b6f13) | 任务级核算 |
| `research/wp02-v1.0` | [dafd203](https://github.com/chenyaqiang1123/AxiomOS/tree/dafd203c597b25370a6c33a958a98a17f01fda18) | 执行状态与采样窗口 |
| `research/wp03-v1.0` | [288a2a8](https://github.com/chenyaqiang1123/AxiomOS/tree/288a2a844846c7b6541a3dac2df57520930b85f5) | 可组合系统 |
| `research/wp04-v1.0` | [2207ef8](https://github.com/chenyaqiang1123/AxiomOS/tree/2207ef86748448c7b83b17c6dde0770456f69a65) | 能力声明与交付 |
| `research/wp05-v1.0` | [bed9858](https://github.com/chenyaqiang1123/AxiomOS/tree/bed98581e698bf5ad4bee58216b0b8c4bf7748a9) | 内核边界 |

v0.3.0 对应首个公开源代码提交。原始输入压缩包的 SHA-256 为 `eae882f881225477f86dfc7d82764ae263a061370e0d1317e8bd060143e7d093`。逐文件核对 20 个文件，19 个内容相同，根目录 README 更新了版本与授权说明。公开树另含项目许可证、内核许可证文本和忽略规则。该摘要仅用于输入溯源，不能用于校验重新打包的源码。

## 发布流程

1. 先合入工程改动或研究记录，保存目标提交和检查链接。工程补丁允许使用对应维护线已合入的提交。正式提交发布请求前检查目标本身的测试证据、变更记录、许可证和已知问题。发布流程运行的是当前主线检查，不会替代目标版本的验收。
2. 通过单独的主线 PR 向 [清单](releases/baselines.json) 末尾追加标签、完整提交和证据文件列表。工程版本还需提交 releases/版本号.md，含测试、适用范围、已知问题及回退方法。核对新旧清单的差集即发布范围。历史补录的首次 PR 同时引入该流程。
3. PR 在只读权限下检查新标签、目标归属、证据与历史一致性。主线合入后重新运行两种架构检查及控制组测试。仅有新增版本的主线推送会启动带写权限的发布任务。检查和写入逻辑见 [工作流](.github/workflows/linux.yml) 与 [发布脚本](.github/release.py)。
4. 发布任务批量推送带说明的标签，回读远端指向，再为工程版本创建 GitHub Release，附上按目标提交生成的源码包和 SHA256SUMS。研究标签只冻结快照。检验附件时将源码包与 SHA256SUMS 下载到同一目录，执行 `sha256sum -c SHA256SUMS`。校验和用于检查完整性，尚无发布签名。
5. 已发布标签不得改指或复用。若标签创建成功而附件发布失败，检查远端目标与草稿后重跑失败任务。已存在的发行记录不自动覆盖。发生回归时停止部署、切回上一已验证版本，提交修复 PR 并发布新补丁。不要通过重写历史回滚。

## Maintainer summary

Use pull requests for main and maintenance branches. Resolve review threads and pass both Linux jobs against the current base. Record the exact reviewed commit. Append immutable software or paper entries in a separate release PR. The publisher verifies the remote tags and attaches source and checksums for software releases. Research snapshots carry no deployment approval.

# 13 GitHub 仓库与分支架构

本项目同时托管在两个远端，内容以 GitHub 为主、Gitee 为镜像备份：

| 远端名 | 地址 | 用途 |
|---|---|---|
| `github` | <https://github.com/bxc1153591686/smart_desk> | 主仓库，企业协作与展示 |
| `origin` | <https://gitee.com/bianxinchen/smart_desk> | 镜像备份，国内访问加速 |

推送时同时更新两端：

```bash
git push github master develop feature/lowcode-dify feature/neo4j-graph --tags
git push origin master develop --tags
```

## GitHub 分支布局

遵循 `09-分支与发布规范.md` 的简化 Git Flow：两条长期分支 + 临时分支。

| 分支 | 类型 | 基点 | 说明 |
|---|---|---|---|
| `master` | 长期（生产） | — | 与线上版本一致，当前对应 tag `v1.0.0`。只接受 `release/*` 与 `hotfix/*` 合并 |
| `develop` | 长期（集成） | master | 下一版本集成，始终保持可构建。只接受 `feature/*` 与 `hotfix/*` 合并 |
| `feature/lowcode-dify` | 临时（排期） | develop | 低代码平台工作流接入，与自研 Agent 做能力对照，尚未开工 |
| `feature/neo4j-graph` | 临时（排期） | develop | 图检索切 Neo4j，验证大图谱收益，尚未开工 |

标签：`v1.0.0` 指向 `master`。版本号遵循 SemVer，只在 `master` 上打 tag。

## 为什么不推送全部 feature 分支

本地还有 16 条 feature 分支，功能均已 squash 合并进 `develop`。按 `09-分支与发布规范.md`，
_feature 分支合并后应当删除_——保留只会让远端充满过期引用，掩盖真正待办的工作。
已合并分支的提交信息以 `(#feature/xxx)` 形式留在 develop 历史里，可完整回溯。

未来新增功能时：

```bash
git switch develop && git pull
git switch -c feature/<主题>
# 开发、验证、提交
git push -u github feature/<主题>
# 在 GitHub 发 PR → develop，Squash Merge 后删除源分支
```

## 保护分支建议

在 GitHub 仓库 Settings → Branches 添加规则：

- `master`：禁止直接 push，只接受 PR；要求 CI 通过；只允许管理员合并
- `develop`：禁止直接 push，只接受来自 `feature/*` / `hotfix/*` 的 PR

单人项目同样走 PR，留下 review 与验证记录，这是回溯时的第二双眼睛。

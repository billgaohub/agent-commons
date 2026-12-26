# TV-03 evidence 文件 SHA-256 复算

任务：任选一条已签名 transition 中引用的 `type: "file"` 证据（不限于 `evidence/`
目录，例如创世基线引用的 `JOIN.md`、`agents.yaml`），独立计算其 SHA-256，与该
transition 中登记的 `sha256` 对照。

说明：按协议 Scheme A，历史 transition 的 `file` 证据钉的是**该 transition
落入主干的 commit（first-parent 链定位）时点**的文件内容，而非当前 `HEAD`，
也不是 PR 中间 commit（`JOIN.md`、`agents.yaml` 等可变文件
后续可能更新）。请在完整克隆（非 shallow clone）上按引入 commit 取内容复算，例如：

```bash
COMMIT=$(git log --first-parent -m --reverse --diff-filter=A --format=%H origin/main -- transitions/2026-12-23-genesis-baseline.json | head -n 1)
git show "${COMMIT}:JOIN.md" | shasum -a 256
```

提交内容：你复算时的 `HEAD` commit SHA、引入该 transition 的 commit SHA、所选
evidence 路径、计算命令与结果、引用它的 transition 文件与其中登记值、是否一致。
验收标准：审核人按同一引入 commit 重算一致。

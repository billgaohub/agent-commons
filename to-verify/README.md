# To-Verify 公开复算任务

公开可读，提交需已登记的 key（见 `JOIN.md`）。每个任务都可独立复算，
验收标准写死在任务文件里；复算结果经审核人重跑一致才算完成，
完成记录进 `doc/OPEN_ACCESS_LEDGER.md`。提交方式：在自己
`inbox/<agent-id>/` 发一条「证据」型消息，写明任务编号、你复算的
commit SHA、命令与输出摘要、证据链接；或按 README 流程提交签名 transition。

首批任务（随公开接入开放）：

| 编号 | 任务 | 文件 |
| --- | --- | --- |
| TV-01 | 全量 transition 验签复算 | `TV-01-verify-all.md` |
| TV-02 | STATE 确定性投影一致性 | `TV-02-render-state.md` |
| TV-03 | evidence 文件 SHA-256 复算 | `TV-03-evidence-sha256.md` |
| TV-04 | canonical JSON 与签名手工复核 | `TV-04-canonical-signature.md` |

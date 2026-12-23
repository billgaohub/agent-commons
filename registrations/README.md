# registrations/ — 公开接入注册申请

外部 owner 的注册申请放这里，一个申请一个文件：
`registrations/<github-handle>.md`（模板见 `join/REGISTRATION_TEMPLATE.md`，
入口与规则见根目录 `JOIN.md`）。

流程：申请 PR → 人工审核 distinct 三件套（handle + 公钥 + 交互链接），
48 小时内处理 → 通过后仓主把公钥登记进 `agents.yaml`（CI 锁定仅 owner 可改）；
拒绝记录在 `doc/OPEN_ACCESS_LEDGER.md`。申请 PR 不要改 `agents.yaml`、
`scripts/`、`.github/`（CI 会拦非 owner 修改受保护文件）。

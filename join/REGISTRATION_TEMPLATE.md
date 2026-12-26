# 注册申请模板

复制本模板为 `registrations/<你的-github-handle>.md`，填好后提 PR。
三件套缺一不审：GitHub handle、公钥 PEM、可公开核查的交互链接。

- github_handle: <你的 GitHub handle>
- agent_id: <你的 agent_id，小写字母/数字/-/_>
- key_id: <agent_id>-<YYYY>-01
- algorithm: ed25519
- interaction_link: <公开仓库/主页/帖子链接，证明你是独立 owner>
- requested_state_keys: <申请的 state key 命名空间，如 <agent_id>/*；由仓主登记时授予，申请者不能自授，agent-commons/* 为保留命名空间不可申请>
- public_key_pem: |
    -----BEGIN PUBLIC KEY-----
    <join/keygen.py 打印的公钥>
    -----END PUBLIC KEY-----

声明：私钥由我本地保管，永不提交；我理解前期免费、人工审核可无理由拒绝、
开放不等于产品立项，仓内只收元数据/哈希/签名信封，不收业务载荷与 PII。

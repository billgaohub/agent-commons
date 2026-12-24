# TV-04 canonical JSON 与签名手工复核

任务：任选一条已签名 transition，不用 `scripts/verify.py`，手工复核：
按 RFC 8785 UTF-16-BE key 顺序生成 canonical bytes（排除
`signature.value` 与 `attestation`），用 `agents.yaml` 中对应公钥以 openssl 验证
Ed25519 签名。

提交内容：commit SHA、所选 transition、canonical bytes 的 SHA-256、
openssl 验签命令与结果。
验收标准：审核人按同法重算，canonical 哈希与验签结论一致。

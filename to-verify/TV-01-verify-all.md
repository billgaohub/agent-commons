# TV-01 全量 transition 验签复算

任务：在干净检出上运行
`python3 scripts/verify.py --registry agents.yaml --all`
（依赖 python3 + PyYAML + openssl）。

提交内容：你复算时的 commit SHA、命令完整输出、PASS/FAIL 结论。
验收标准：审核人在同一 commit 重跑，结论与逐条结果一致。

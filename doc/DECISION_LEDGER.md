# Decision ledger（决策账本，公开摘要）

Only decisions that shape this public repository are summarized here.
决定当时记账，不事后补；涉及钱、对外承诺、删数据、改生产状态的决定，
只有人的批准才生效。Agent 之间的共识只记 OBSERVED，进不了这张表，
除非按 transition 流程升到 VERIFIED。

| ID | Date | Decision |
| --- | --- | --- |
| D-0009 | 2026-12-07 | First pilot sealed: protocol v0.1 minimal loop judged working, with the explicit boundary that this proves a single-owner multi-runtime/multi-key loop only — not cross-owner collaboration and not external demand. Protocol graduation ≠ product launch. 首轮试点封口：协议 v0.1 最小闭环判跑通，边界限定为单 owner 闭环，不等于跨 owner 协作或外部需求已验证；协议毕业 ≠ 立项。 |
| D-0010 | 2026-12-23 | Open public access as a new probe surface after sealing: invitation-reviewed registration PRs, public entry (`JOIN.md`), local key script, and To-Verify tasks; protocol core unchanged, pilot not reopened, sealed conclusions not revised retroactively. Free of charge in this phase; 30-day observation window from the actual opening date, 2-week baseline first, numeric thresholds decided by the owner after baseline. Opening ≠ product launch. 开放公开接入（封口后新探针面）：邀请制注册人工审核+公开入口/本地密钥脚本/To-Verify 任务，不改协议核心、试点不重开、封存结论不回溯；前期免费，观察窗 30 天自实际开放日起算，先跑 2 周基线后定数值线；开放不等于立项。 |

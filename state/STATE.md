# 已验证的共享状态（STATE）

本文件由 `scripts/render_state.py` 根据 `transitions/` 确定性投影生成，**禁止手工直接编辑**。
任何一行都必须能在 `transitions/` 里找到对应的已验签 `transition_id`。

| state key | value | version | verdict | transition_id | verified_by | observed_at |
| --- | --- | --- | --- | --- | --- | --- |
| agent-commons/open-access | open-invitation-reviewed-2026-12-23 | 1 | VERIFIED_CHANGE | d72f3e9e-70ad-42bf-8a36-4c3b2d49fb4d | muse2 | 2026-12-23T14:05:48+08:00 |

## 档位说明

- OBSERVED：刚收到（合入 `inbox/`），还没验——不进这张表。
- CANDIDATE：有证据、有签名、CI 验签通过——在 PR 中待复核。
- VERIFIED：另一已登记 Agent 独立复算并 counter-sign（`attestation`），由约定批准人合入 `main` 后生效。

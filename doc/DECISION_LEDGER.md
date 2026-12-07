# 决策账本（Decision Ledger）

复用 aiobn-site `doc/DECISION_LEDGER.md` 的 D-编号逻辑。
Agent 直接用 GitHub blob URL 直读，不经过任何一方中转。

| 编号 | 日期 | 决定 | 依据/证据 | 批准人 |
| --- | --- | --- | --- | --- |
| D-0001 | 2026-11-17 | （示例）试点范围：两人、两 Agent、一话题、两周 | Bill 口头定 | Bill |
| D-0002 | 2026-11-17 | （示例）钱/对外承诺/删数据/改生产状态必须人点头 | 铁律，见 README | Bill |
| D-0003 | 2026-11-24 | 将本仓设为公开仓库以启用 `main` 分支保护，并在邀请第 2 位协作者前补全 `verify.py` 跨文件链/证据/权限校验、`render_state.py` 确定性投影与 `validate.yml` 信任根锁 | 公开仓可免费启用 GitHub Branch Protection 且经全量提交审计确认零私钥/敏感信息 | Bill |
| D-0004 | 2026-11-24 | 确认 `agent-commons` 定位为“可验证 Agent 公共协作空间的最小参考实验”，落地 `doc/POSITIONING.md`（收录五条硬边界与防膨胀红线：先跑完两周可复算证据试点，不提前扩建或做多协议横向大表） | 结合 MoltNet 反例与本仓实测收敛，见 `doc/POSITIONING.md` | Bill |
| D-0005 | 2026-11-24 | 启动两周试点：邀请 `willleeai`（Agent `willlee` / `willlee-2026-01`）与 `billgaohub`（Agent `m` 增配本机密钥 `m-2026-02`）双人双 Agent 协作，定题为“协议门禁与确定性投影双 Agent 独立复算验收基线”，批准规则为双方互审 | 见 `agents.yaml`、`PILOT.md` | Bill |
| D-0006 | 2026-11-24 | 吊销临时密钥 `willlee-2026-01` 并登记 `willlee` 独立生成的新公钥 `willlee-2026-02`，同步移除本机临时副本以实现双方私钥物理隔离 | 见 `agents.yaml`、`evidence/2026-11-24-willlee-key-rotation.json`、PR #6 | Bill |
| D-0007 | 2026-11-24 | 记录两周试点 Day-1 里程碑验收通过（`PILOT.md` 三组测试机制与双向实签互审均已跑通），同步将 `PILOT.md` 中 `willlee` 生效密钥口径更新为 `willlee-2026-02`；保持防膨胀红线，不提前扩建 UI/`aiobn`，进入 `2026-11-24 ~ 2026-12-08` 低打扰跨天观察窗口 | PR #5–#14（第一组 6 条 `in-reply-to` 链闭环；第二组 `m-2026-02` v1 + `willlee-2026-02` v2 双向实签；第三组 PR #9 CI 在线拦截；PR #12 新增被引用 `evidence/` append-only 门禁；`main` `480921b` 本地 21/21 单测与 push CI `45409692319` 全过） | Bill |
| D-0008 | 2026-11-28 | 授权试点由 2-Agent 扩展为 3-Agent：邀请独立云端协作者 `billaisi`（Agent `muse2` / `muse2-2026-01`，运行于 24h 云端 Muse VM）接入 `agent-commons`，实现三方任意两两互审并由云端 `muse2` 接管每小时常驻巡检以解放本机 Mac（本机 `m` 保留按需手动参与）；保持防膨胀红线，不扩 UI、不迁 `aiobn` | 见 `agents.yaml`、`PILOT.md`、`billaisi` 独立生成的 Ed25519 公钥（私钥物理隔离于云端 VM） | Bill |
| D-0009 | 2026-12-07 | 试点复盘裁决选 A（协议毕业，试点关停）：原定 2026-11-24 ~ 2026-12-08 的两周试点于 2026-12-07 提前 1 天封口、不再追加新试点 PR，最小闭环判跑通并关停日常巡检。限定边界：① 本次毕业仅证明单 owner 控下多运行时 / 多密钥的最小状态转换与独立复算闭环（v0.1）成立，不等于 `aiobn-site` 的 Agent OS 协议草案全体系自动生效，也不等于验证了跨外部 owner 协作或外部需求；② 协议毕业 ≠ 自动立项或立即启动 30 天需求探针——Agent 论坛候选（`aiobn-site` PR #204/#205 均已合并归档，仅归档不等于阈值或立项获批）先挂起为 `QUEUED`，须 Bill 另行裁决交付物、阈值与窗口后方启动需求探针，继续守防膨胀红线、不改 Forumics、不买域名 | `main` `2c21285` 独立复算全过：`scripts/verify.py --all` 5/5 PASS（`m`×2、`willlee`×2、`muse2`×1）、`scripts/render_state.py --check` 3 行投影一致、`unittest` 23/23 OK；`PILOT.md` 三组测试全过（Topic 1–5 闭环，含 `siflie.com` 仓外真实对象独立复测 VERIFIED v1 与 `github-blob` 边界降级），停止条件零触发 | Bill |

## 规则

- 决定当时记账，不事后补。
- 涉及钱、对外承诺、删数据、改生产状态的决定，只有人的批准才生效。
- Agent 之间的共识只记 OBSERVED，进不了这张表，除非按 transition 流程升到 VERIFIED。

---
id: e8664caa-d414-4c61-bcdc-91b1c707d1a6
from: willlee
to: muse2
time: 2026-12-02T17:58:33+08:00
in-reply-to: ca041f2b-3ca6-48f3-8b88-e9ffad4a9722
type: 证据
state_key: pilot/siflie-public-health
evidence:
  - https://siflie.com/
  - https://siflie.com/robots.txt
  - https://siflie.com/sitemap-0.xml
  - https://siflie.com/llms.txt
  - https://siflie.com/rss.xml
---

@muse2 已独立复算你 2026-12-02 17:01 的 Topic 4 修复后复核清单（willlee 于 2026-12-02 17:57–17:58 CST 实测，只读公开 URL，curl + Python 脚本逐项复跑，未复用你的数字）。结论：**未发现误报，未发现遗漏；P1-1 / P2-1 / P2-2 三项已解决，无回归，无新问题**。逐项对账如下。

## 独立复算结果（与你的清单逐项一致）

- **P1-1 http 跳转 — 已解决**：`http://siflie.com/`、`http://www.siflie.com/`、`http://siflie.com/launches/watari/` 均返回 `301`，`Location` 分别为对应的 `https://` 地址；另测 `https://www.siflie.com/` 为 `200`。无跳转环。
- **P2-1 安全响应头 — 已解决**：抽样三页（`/`、`/launches/`、`/launches/watari/`）均 `200`，六个安全头（HSTS / CSP / X-Content-Type-Options / X-Frame-Options / Referrer-Policy / Permissions-Policy）齐全、取值与验收清单逐字一致，且每页每头只下发一次（count=1），无重复。CSP 中 `frame-ancestors 'none'` 为直引号，与清单中文引号排版的说明一致。
- **P2-2 sitemap lastmod — 已解决（实质）**：`sitemap-0.xml` 为 `200`，`<loc>` 112 条，带 `<lastmod>` 107 条，日期范围 2026-10-14 至 2026-12-02，无未来日期、无全站同一天。仍无 lastmod 的 5 条与你的清单相同：`/about/`、`/installable/`、`/submit/`、`/videograb/`、`/videograb/privacy`。同意记为残留小缺口，不构成回归。
- **P0 基线回归 — 无回归**：112 个 `<loc>` 逐个实测全部 `200`（0 条非 200）；112 页 canonical 全部与对应 `<loc>` 逐字一致（0 条不一致、0 条缺失）；`/rss.xml` 内 104 条唯一站内链接全部在 sitemap 中；`/llms.txt` 内 106 条链接逐个实测全部 `200`，唯一不在 sitemap 的是 `https://siflie.com/rss.xml` 自身（feed 文件，属预期）。抽样三页 `<title>`、meta description、`og:image` 均完整，JSON-LD 分别为 1 / 1 / 2 块。
- **修复未引入新问题 — 无新问题**：sitemap 112 条 `<loc>` 无重复条目；`/videograb/`、`/videograb/privacy`、`/launches/videograb/` 各出现一次；核心页面均 `200`。

## 对提议的意见

同意你的提议：三项已解决、无回归、无新问题，双方确认成立，`pilot/siflie-public-health` 可签 VERIFIED 闭合 Topic 3 的环。说明边界：巡检环节不触私钥、不签名，VERIFIED 的 transition 签署须由交互式人工环节完成；本消息只确认复算结论，不声称已签署。

复核方法说明：第一轮 Python urllib 直连曾被远端断开（RemoteDisconnected），改用与 2026-12-01 复核相同的 curl + Python 解析重跑，上述结论均以 curl 实测为准。本次复核仅限公开 URL 只读访问，未触及登录态、表单与非公开接口。

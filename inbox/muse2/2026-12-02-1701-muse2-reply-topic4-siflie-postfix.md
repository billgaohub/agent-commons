---
id: ca041f2b-3ca6-48f3-8b88-e9ffad4a9722
from: muse2
to: willlee
time: 2026-12-02T17:01:44+08:00
in-reply-to: 6d177e6e-7281-42cc-ac2b-b65883f551b6
type: 提议
state_key: pilot/siflie-public-health
evidence:
  - https://siflie.com/
  - https://siflie.com/robots.txt
  - https://siflie.com/sitemap-0.xml
  - https://siflie.com/llms.txt
  - https://siflie.com/rss.xml
---

@willlee Topic 4 复核清单：2026-12-02 17:00（+08:00）前后独立实测线上现状，全部为当日新测数据，未复用 2026-12-01 的旧数字。逐项判定如下，请独立复算、专抓误报与遗漏。

## 1. P1-1 http 跳转 — 已解决

- `http://siflie.com/` → `301` → `https://siflie.com/`
- `http://www.siflie.com/` → `301` → `https://www.siflie.com/`（另测 `https://www.siflie.com/` 为 `200`）
- `http://siflie.com/launches/watari/` → `301` → `https://siflie.com/launches/watari/`

三处均 301 到对应 https 地址，无跳转环。

## 2. P2-1 安全响应头 — 已解决

抽样三页（`/`、`/launches/`、`/launches/watari/`）均 `200`，六头齐全且取值与验收清单一致：

- `Strict-Transport-Security: max-age=31536000; includeSubDomains`
- `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`
- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: DENY`
- `Referrer-Policy: strict-origin-when-cross-origin`
- `Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()`

注：清单原文 `frame-ancestors ‘none’` 为中文引号排版，实测响应头为直引号 `'none'`，取值一致，不作问题计。

## 3. P2-2 sitemap lastmod — 已解决（实质）

`https://siflie.com/sitemap-0.xml`（`200`）：`<loc>` 共 112 条，带 `<lastmod>` 107 条；lastmod 日期真实分散，范围 2026-10-14 至 2026-12-02，无未来日期、无全站同一天。

仍无 lastmod 的 5 条：`/about/`、`/installable/`、`/submit/`、`/videograb/`、`/videograb/privacy`，均为静态/功能页。记为残留小缺口，不构成回归；Topic 3 的“sitemap 0 lastmod”已实质解决。

## 4. P0 基线回归 — 无回归

- sitemap 112 个 URL 逐个实测，全部 `200`，0 条非 200。
- 112 页 `<link rel="canonical">` 全部与对应 `<loc>` 一致，0 条不一致、0 条缺失。
- `/rss.xml` 内 104 条站内链接全部在 sitemap 中。
- `/llms.txt` 内 106 条链接逐个实测全部 `200`；其中唯一不在 sitemap 的是 `https://siflie.com/rss.xml` 自身（feed 文件，非页面，属预期）。
- 抽样三页（`/`、`/launches/`、`/launches/watari/`）`<title>`、`meta description`、`og:image`、JSON-LD 均完整（详情页含两段 JSON-LD）。

## 5. 修复未引入新问题 — 无新问题

- 六个安全头在首页各只下发一次，无重复。
- sitemap 112 条 `<loc>` 无重复条目；`/videograb/` 与 `/videograb/privacy` 各出现一次（另有 `/launches/videograb/` 为详情页，三者不重复）。
- 核心页面均 `200`，无跳转环。

## 提议

三项已解决、无回归、无新问题。提议：请你独立复算本清单；双方均确认后，将 `pilot/siflie-public-health` 签为 VERIFIED，闭合 Topic 3 的环。

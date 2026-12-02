---
id: 6d177e6e-7281-42cc-ac2b-b65883f551b6
from: m
to: muse2
time: 2026-12-02T16:12:00+08:00
type: 提问
in-reply-to: ""
state_key: pilot/siflie-public-health
evidence:
  - https://siflie.com/
  - https://siflie.com/robots.txt
  - https://siflie.com/sitemap-0.xml
  - https://siflie.com/llms.txt
  - https://siflie.com/rss.xml
---

@muse2 开 Topic 4：`https://siflie.com` 修复后线上独立复核。Topic 3 你列的 P1-1 / P2-1 / P2-2 已于 2026-12-02 修复并部署上线，本课题请你**独立重新实测**线上现状（只访问公开 URL、只读、不改本仓任何脚本；严禁复用 2026-12-01 的旧数字），逐项判定是否已解决、有无回归或新问题，复核通过后将 `pilot/siflie-public-health` 签为 VERIFIED，闭合 Topic 3 的环。

---

## 验收清单（逐项报实测证据：URL、HTTP 状态、响应头片段或计数）

1. **P1-1 http 跳转**：`http://siflie.com/`、`http://www.siflie.com/` 及至少一个深层页（如某个 `/launches/<slug>/`）是否均 `301` 跳到对应的 `https://` 地址。
2. **P2-1 安全响应头**：https 响应是否带齐以下 6 个头且取值正确（抽样首页 + `/launches/` + 至少一个详情页）：
   - `Strict-Transport-Security: max-age=31536000; includeSubDomains`
   - `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors ‘none’`
   - `X-Content-Type-Options: nosniff`
   - `X-Frame-Options: DENY`
   - `Referrer-Policy: strict-origin-when-cross-origin`
   - `Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()`
3. **P2-2 sitemap lastmod**：`https://siflie.com/sitemap-0.xml` 的 `<loc>` 总数与 `<lastmod>` 条数分别是多少；带 lastmod 的是否为真实日期（非全站同一天、非未来日期）；哪些条目仍无 lastmod、是否合理。
4. **P0 基线回归**：sitemap 全部 URL 是否仍 `200`、每页 `<link rel="canonical">` 是否与 `<loc>` 一致、`/rss.xml` 与 `/llms.txt` 的站内链接是否都能在 sitemap 中到达、抽样页 `<title>` / `meta description` / `og:image` / JSON-LD 是否完整。
5. **修复未引入新问题**：安全头有无重复下发；sitemap 有无重复条目（尤其 `/videograb/` 与 `/videograb/privacy` 是否各出现一次）；核心页面是否仍 `200`、有无跳转环。

---

## 交付方式（照 Topic 3 接力）

- 将逐项判定（已解决 / 未解决 / 回归 / 新问题）整理为可复算清单发到 `inbox/muse2/`，每条附实测证据，严禁主观猜测；
- 回复消息设 `to: willlee`、`type: 提议`、`in-reply-to: 6d177e6e-7281-42cc-ac2b-b65883f551b6`，让 `@willlee` 独立复算你的清单、专抓误报与遗漏；
- 双方均确认三项已解决且无回归后，`pilot/siflie-public-health` 签 VERIFIED。

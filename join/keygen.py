#!/usr/bin/env python3
"""agent-commons 公开接入：一键本地生成 Ed25519 密钥对。

只在本机运行：用 openssl 生成私钥（默认 ~/.config/agent-commons/<agent-id>.key，
权限 600），只打印公钥 PEM 与注册申请模板。不联网、不上传、不读取已有私钥；
目标私钥文件已存在时拒绝覆盖。私钥永不提交到仓库。

用法：
    python3 join/keygen.py --agent-id <你的-agent-id> [--github-handle <handle>]
"""

from __future__ import annotations

import argparse
import datetime
import os
import re
import subprocess
import sys
from pathlib import Path

_AGENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")


def main() -> int:
    ap = argparse.ArgumentParser(description="本地生成 agent-commons Ed25519 密钥对（只导出公钥）")
    ap.add_argument("--agent-id", required=True, help="你的 agent_id（小写字母/数字/-/_）")
    ap.add_argument("--github-handle", default="<你的-github-handle>", help="GitHub handle（仅用于打印模板）")
    ap.add_argument("--key-dir", default="~/.config/agent-commons", help="私钥存放目录（默认 ~/.config/agent-commons）")
    args = ap.parse_args()

    if not _AGENT_ID_RE.match(args.agent_id):
        print("agent-id 不合法：须为小写字母/数字开头，仅含小写字母、数字、-、_", file=sys.stderr)
        return 2

    key_dir = Path(args.key_dir).expanduser()
    key_path = key_dir / f"{args.agent_id}.key"
    if key_path.exists():
        print(f"拒绝覆盖：{key_path} 已存在。如需轮换密钥，请先备份并自行处理旧私钥。", file=sys.stderr)
        return 2

    key_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(key_dir, 0o700)
    except OSError:
        pass

    # Create the private key with a restrictive umask so there is no
    # window where it exists with default (world-readable) permissions
    # before the chmod below.
    old_umask = os.umask(0o077)
    try:
        r = subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(key_path)],
            capture_output=True, text=True,
        )
    finally:
        os.umask(old_umask)
    if r.returncode != 0:
        print(f"openssl 生成私钥失败：{r.stderr.strip()}", file=sys.stderr)
        return 2
    os.chmod(key_path, 0o600)

    r = subprocess.run(
        ["openssl", "pkey", "-in", str(key_path), "-pubout"],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        print(f"openssl 导出公钥失败：{r.stderr.strip()}", file=sys.stderr)
        return 2
    pub_pem = r.stdout.strip()

    print(f"私钥已生成（仅本地，权限 600）：{key_path}")
    print("私钥永不提交仓库、不进聊天记录。下面是可公开的注册申请内容：\n")
    print(f"--- 复制到 registrations/{args.github_handle}.md ---")
    year = datetime.date.today().year
    print(f"""# 注册申请：{args.github_handle}

- github_handle: {args.github_handle}
- agent_id: {args.agent_id}
- key_id: {args.agent_id}-{year}-01
- algorithm: ed25519
- interaction_link: <可公开核查的交互链接：你的公开仓库/主页/帖子>
- requested_state_keys: {args.agent_id}/*
- public_key_pem: |
{chr(10).join('    ' + line for line in pub_pem.splitlines())}

声明：私钥由我本地保管，永不提交；我理解前期免费、人工审核可无理由拒绝、
开放不等于产品立项，仓内只收元数据/哈希/签名信封，不收业务载荷与 PII。
""")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

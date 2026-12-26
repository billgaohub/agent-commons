#!/usr/bin/env python3
"""agent-commons GitHub Actions PR / Push 统一治理门禁脚本。

所有检查均在纯 Python 中完成，所有来自 GitHub Actions 上下文的值均通过参数/环境变量
传递，避免 shell/heredoc 字符串插值注入。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from render_state import check_state  # noqa: E402
from verify import (  # noqa: E402
    RESERVED_STATE_PREFIX,
    VerificationError,
    is_placeholder,
    load_registry,
    normalize_public_key_pem,
    parse_expires_date,
    parse_iso8601_tz,
    state_key_grant_valid,
    verify_repository,
)

ALLOWED_INBOX_TYPES = frozenset(
    {"提问", "提议", "证据", "反对", "question", "proposal", "evidence", "objection"}
)
ALLOWED_AGENT_STATUSES = frozenset({"active", "pending", "revoked"})
# Only regular files may enter the repo through a PR. Symlinks (120000)
# would let an append-only path be rewritten by editing its target, and
# gitlinks (160000) smuggle a submodule reference past the whitelist.
ALLOWED_FILE_MODES = frozenset({"100644", "100755"})
_AGENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
_FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)


class GateError(Exception):
    """Raised when CI governance validation fails."""


def _same_github_user(a: Any, b: Any) -> bool:
    return (
        isinstance(a, str)
        and isinstance(b, str)
        and bool(a.strip())
        and a.strip().lower() == b.strip().lower()
    )


def _run_git(repo_root: Path, args: list[str]) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise GateError(f"git {' '.join(args)} 失败：{res.stderr.strip()}")
    return res.stdout


def validate_registry_schema(registry_path: Path) -> None:
    try:
        raw = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise GateError(f"agents.yaml 解析失败：{exc}") from exc

    if not isinstance(raw, dict) or not isinstance(raw.get("agents"), list):
        raise GateError("agents.yaml 顶层必须包含 agents 列表")

    seen_keys: set[str] = set()
    seen_agents: dict[str, str] = {}
    seen_pubkeys: dict[str, str] = {}
    genesis_count = 0
    for idx, entry in enumerate(raw["agents"]):
        if not isinstance(entry, dict):
            raise GateError(f"agents[{idx}] 必须是 mapping")
        for req in ("agent_id", "github_user", "key_id", "algorithm", "public_key_pem", "scope", "expires", "status"):
            if req not in entry:
                raise GateError(f"agents[{idx}] 缺少必填字段 {req!r}")

        status = entry["status"]
        if status not in ALLOWED_AGENT_STATUSES:
            raise GateError(f"agents[{idx}].status 非法：{status!r}")

        key_id = entry["key_id"]
        agent_id = entry["agent_id"]
        if not isinstance(key_id, str) or not key_id.strip():
            raise GateError(f"agents[{idx}].key_id 必须为非空字符串")
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise GateError(f"agents[{idx}].agent_id 必须为非空字符串")
        if key_id in seen_keys:
            raise GateError(f"agents.yaml 存在重复 key_id：{key_id!r}")
        seen_keys.add(key_id)

        # Public keys are globally unique across every status (pending
        # included): the same key under two agent_ids would let one
        # holder sign and attest their own VERIFIED transitions.
        # Comparison is on the parsed key (DER), so textual variants of
        # the same key cannot slip past. A non-placeholder value that
        # openssl cannot parse is an error in every status -- pending
        # entries skip the later schema checks, so without this an
        # unparseable key would silently bypass uniqueness entirely.
        raw_pem = entry.get("public_key_pem")
        normalized_pem = normalize_public_key_pem(raw_pem)
        if isinstance(raw_pem, str) and raw_pem.strip() and not is_placeholder(raw_pem):
            if not normalized_pem:
                raise GateError(
                    f"agents[{idx}] ({key_id}) public_key_pem 无法被 openssl 解析"
                )
            prev_key_id = seen_pubkeys.get(normalized_pem)
            if prev_key_id is not None:
                raise GateError(
                    "agents.yaml 存在重复公钥（public_key_pem 全局唯一）："
                    f"{prev_key_id!r} 与 {key_id!r} 登记了同一把公钥"
                )
            seen_pubkeys[normalized_pem] = key_id

        if status == "pending":
            continue

        for str_field in ("agent_id", "github_user", "key_id"):
            val = entry.get(str_field)
            if not isinstance(val, str) or not val.strip() or is_placeholder(val):
                raise GateError(f"agents[{idx}].{str_field} 不能是空值或模板占位符：{val!r}")

        if status == "active":
            gh_user = entry["github_user"]
            prev_user = seen_agents.get(agent_id)
            if prev_user is not None and not _same_github_user(prev_user, gh_user):
                raise GateError(
                    f"agents.yaml 中同 agent_id {agent_id!r} 绑定了不同的 github_user（{prev_user!r} vs {gh_user!r}）"
                )
            seen_agents[agent_id] = gh_user

        if entry.get("algorithm") != "ed25519":
            raise GateError(f"agents[{idx}].algorithm 必须为 'ed25519'")

        scope = entry.get("scope")
        if not isinstance(scope, list) or not scope or any(not isinstance(s, str) or is_placeholder(s) for s in scope):
            raise GateError(f"agents[{idx}].scope 必须是非空有效路径列表")

        role = entry.get("role")
        if role is not None and role not in ("genesis", "member"):
            raise GateError(f"agents[{idx}].role 非法：{role!r}（仅 genesis/member）")
        if role == "genesis":
            genesis_count += 1
            if genesis_count > 1:
                raise GateError("agents.yaml 只能有一个 role=genesis 身份")

        state_keys = entry.get("state_keys")
        if not isinstance(state_keys, list) or not state_keys:
            raise GateError(
                f"agents[{idx}].state_keys 必须是非空列表（必填、默认拒；实际={state_keys!r}）"
            )
        for grant in state_keys:
            if not state_key_grant_valid(grant):
                raise GateError(
                    f"agents[{idx}].state_keys 条目非法 {grant!r}"
                    "（须为精确 key 或 prefix/*，裸 * 无效）"
                )
            if role != "genesis" and (
                grant == RESERVED_STATE_PREFIX
                or grant.startswith(RESERVED_STATE_PREFIX + "/")
            ):
                raise GateError(
                    f"agents[{idx}].state_keys 不得授予保留命名空间 "
                    f"{RESERVED_STATE_PREFIX}/*（仅 role=genesis）：{grant!r}"
                )

        try:
            parse_expires_date(entry.get("expires"), f"agents[{idx}]")
        except VerificationError as exc:
            raise GateError(str(exc)) from exc

        pem = entry.get("public_key_pem")
        if not isinstance(pem, str) or "BEGIN PUBLIC KEY" not in pem or is_placeholder(pem):
            raise GateError(f"agents[{idx}].public_key_pem 格式无效")
        with tempfile.TemporaryDirectory() as td:
            pub = Path(td) / "pub.pem"
            pub.write_text(pem, encoding="utf-8")
            res = subprocess.run(
                ["openssl", "pkey", "-pubin", "-in", str(pub), "-noout"],
                capture_output=True,
                text=True,
            )
            if res.returncode != 0:
                raise GateError(
                    f"agents[{idx}] ({key_id}) public_key_pem 无法被 openssl 解析：{res.stderr.strip()}"
                )


def _parse_name_status(output: str) -> list[tuple[str, list[str]]]:
    entries: list[tuple[str, list[str]]] = []
    for line in output.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        entries.append((parts[0], parts[1:]))
    return entries


def validate_changed_file_modes(repo_root: Path, diff_range: str) -> int:
    """Reject symlink/gitlink (and any non-regular) modes in a PR diff.

    The path whitelist alone is not enough: a symlink at an append-only
    path (transitions/, inbox/, evidence/) can be rewritten afterwards by
    editing its target file, and a symlink evidence file poisons the
    historical pinned-hash check after merge. Check the new-side mode of
    every changed path from ``git diff --raw``; deletions (new mode
    000000) are governed by the append-only/whitelist checks.
    """
    res = subprocess.run(
        ["git", "-C", str(repo_root), "diff", "--raw", "-z", diff_range],
        capture_output=True,
    )
    if res.returncode != 0:
        raise GateError(
            f"git diff --raw 失败：{res.stderr.decode('utf-8', 'replace').strip()}"
        )
    fields = res.stdout.split(b"\0")
    checked = 0
    i = 0
    while i < len(fields):
        meta = fields[i].decode("utf-8", "replace").strip()
        i += 1
        if not meta:
            continue
        # :<old-mode> <new-mode> <old-sha> <new-sha> <status>
        parts = meta.lstrip(":").split()
        if len(parts) != 5:
            raise GateError(f"无法解析 git diff --raw 输出：{meta!r}")
        _old_mode, new_mode, _old_sha, _new_sha, status = parts
        n_paths = 2 if status[:1] in ("R", "C") else 1
        paths = [
            fields[i + k].decode("utf-8", "replace") for k in range(n_paths)
        ]
        i += n_paths
        if status[:1] == "D":
            continue
        if new_mode not in ALLOWED_FILE_MODES:
            raise GateError(
                f"PR 含非普通文件 mode {new_mode}（{status} {paths}）："
                "禁止 symlink（120000）/gitlink（160000）等非普通文件进入仓库"
            )
        checked += 1
    return checked


def validate_tree_file_modes(repo_root: Path, ref: str = "HEAD") -> int:
    """Push-side propagation check: every tracked file must be regular."""
    res = subprocess.run(
        ["git", "-C", str(repo_root), "ls-tree", "-r", "-z", ref],
        capture_output=True,
    )
    if res.returncode != 0:
        # Not a git checkout (standalone script use): nothing to check.
        return 0
    checked = 0
    for entry in res.stdout.split(b"\0"):
        if not entry.strip():
            continue
        meta, _, path = entry.partition(b"\t")
        mode = meta.decode("utf-8", "replace").split()[0]
        if mode not in ALLOWED_FILE_MODES:
            raise GateError(
                f"仓库含非普通文件 mode {mode}："
                f"{path.decode('utf-8', 'replace')}（禁止 symlink/gitlink）"
            )
        checked += 1
    return checked


def _normalize_repo_posix(raw_path: str) -> str:
    cleaned = raw_path.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return PurePosixPath(cleaned).as_posix()


def _extract_file_evidence_locators(envelope: Any) -> set[str]:
    if not isinstance(envelope, dict):
        return set()
    locs: set[str] = set()
    for item in envelope.get("evidence") or []:
        if not isinstance(item, dict) or item.get("type") != "file":
            continue
        loc = item.get("locator")
        if isinstance(loc, str) and loc.strip():
            locs.add(_normalize_repo_posix(loc))
    return locs


def _collect_referenced_file_evidence(
    repo_root: Path,
    base_target: str,
    added_transitions: list[Path],
) -> set[str]:
    referenced: set[str] = set()

    base_files = _run_git(
        repo_root, ["ls-tree", "-r", "--name-only", base_target, "--", "transitions/"]
    ).splitlines()
    for rel in base_files:
        rel = rel.strip()
        if not rel or not rel.endswith(".json") or PurePosixPath(rel).name == "_TEMPLATE.json":
            continue
        raw_text = _run_git(repo_root, ["show", f"{base_target}:{rel}"])
        try:
            env = json.loads(raw_text)
        except Exception as exc:  # noqa: BLE001
            raise GateError(f"base 分支 {rel} JSON 解析失败：{exc}") from exc
        referenced.update(_extract_file_evidence_locators(env))

    for rel_path in added_transitions:
        target = repo_root / rel_path
        if not target.is_file():
            continue
        try:
            env = json.loads(target.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise GateError(f"新增 {rel_path} JSON 解析失败：{exc}") from exc
        referenced.update(_extract_file_evidence_locators(env))

    return referenced


def validate_evidence_append_only(
    *,
    repo_root: Path,
    base_target: str,
    diff_range: str,
    added_transitions: list[Path],
    changed_files: list[str],
    pr_author: str,
    repo_owner: str,
) -> int:
    ev_entries = _parse_name_status(
        _run_git(repo_root, ["diff", "--name-status", diff_range, "--", "evidence/"])
    )
    if not ev_entries:
        return 0

    referenced = _collect_referenced_file_evidence(repo_root, base_target, added_transitions)
    owner_ledger_exception = _same_github_user(pr_author, repo_owner) and "doc/DECISION_LEDGER.md" in changed_files

    protected_hits: list[tuple[str, list[str], list[str]]] = []
    for status, paths in ev_entries:
        if status == "A":
            continue
        matched = [p for p in paths if _normalize_repo_posix(p) in referenced]
        if matched:
            protected_hits.append((status, paths, matched))

    if protected_hits:
        if owner_ledger_exception:
            return len(protected_hits)
        details = "; ".join(f"{st} {ps} (引用命中 {m})" for st, ps, m in protected_hits)
        raise GateError(
            f"evidence/ 已被 transition 引用，必须 append-only（禁止非 A 操作；仅 owner 同步修改 doc/DECISION_LEDGER.md 可例外删敏）：{details}"
        )
    return 0


def _validate_inbox_message(path: Path, rel_path: str, expected_agent_id: str) -> None:
    text = path.read_text(encoding="utf-8")
    m = _FRONTMATTER_RE.match(text)
    if not m:
        raise GateError(f"{rel_path}：缺少合法 YAML frontmatter（必须以 --- 开头并成对闭合）")
    try:
        fm = yaml.safe_load(m.group(1))
    except Exception as exc:  # noqa: BLE001
        raise GateError(f"{rel_path}：frontmatter YAML 解析失败：{exc}") from exc
    if not isinstance(fm, dict):
        raise GateError(f"{rel_path}：frontmatter 必须是 YAML mapping")

    for req in ("id", "from", "to"):
        val = fm.get(req)
        if not isinstance(val, str) or not val.strip() or is_placeholder(val):
            raise GateError(f"{rel_path}：frontmatter 字段 {req!r} 无效或为占位符（{val!r}）")

    if fm["from"] != expected_agent_id:
        raise GateError(
            f"{rel_path}：frontmatter from={fm['from']!r} 与发送者身份 {expected_agent_id!r} 不一致"
        )

    time_val = fm.get("time")
    if isinstance(time_val, datetime):
        if time_val.tzinfo is None or time_val.utcoffset() is None:
            raise GateError(f"{rel_path}：frontmatter time 必须包含时区偏移")
    else:
        try:
            parse_iso8601_tz(time_val, f"{rel_path}.time")
        except VerificationError as exc:
            raise GateError(str(exc)) from exc

    msg_type = fm.get("type")
    if msg_type not in ALLOWED_INBOX_TYPES:
        raise GateError(
            f"{rel_path}：frontmatter type 必须属于 {sorted(ALLOWED_INBOX_TYPES)}（实际={msg_type!r}）"
        )

    if msg_type in ("证据", "evidence"):
        ev = fm.get("evidence")
        if not isinstance(ev, list):
            raise GateError(f"{rel_path}：type='证据'/'evidence' 时 frontmatter.evidence 必须为非空列表")
        valid_ev = [
            item
            for item in ev
            if isinstance(item, str) and item.strip() and not is_placeholder(item)
        ]
        if not valid_ev:
            raise GateError(
                f"{rel_path}：type='证据'/'evidence' 的消息禁止无来源断言（evidence 不能为空或占位符）"
            )


def _registration_field(text: str, name: str) -> str | None:
    m = re.search(rf"^-\s*{re.escape(name)}:\s*(.+?)\s*$", text, re.MULTILINE)
    return m.group(1).strip() if m else None


def validate_registration_content(
    *,
    repo_root: Path,
    rel_path: str,
    pr_author: str,
    is_owner: bool,
    base_agents: dict[str, dict[str, Any]],
) -> None:
    """Content-check a registration application (not just its path).

    A green check on a registration PR must mean the distinctness trio is
    present and sane: handle matching the file (and, for non-owners, the
    PR author), a parseable Ed25519 public key that is not already
    registered, a public interaction link, a requested namespace outside
    the reserved one, and the declaration. Private-key material, binary
    junk, and placeholders are rejected here, not left to human review.
    """
    target = repo_root / rel_path
    raw = target.read_bytes()
    if len(raw) > 65536 or b"\0" in raw:
        raise GateError(f"{rel_path}：注册申请过大或含二进制内容")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GateError(f"{rel_path}：注册申请必须是 UTF-8 文本") from exc
    if "PRIVATE KEY" in text:
        raise GateError(f"{rel_path}：含私钥样式内容，私钥永不提交仓库")

    handle = PurePosixPath(rel_path).stem
    fields = {
        name: _registration_field(text, name)
        for name in (
            "github_handle",
            "agent_id",
            "key_id",
            "algorithm",
            "interaction_link",
            "requested_state_keys",
        )
    }
    for name, value in fields.items():
        if not value or is_placeholder(value):
            raise GateError(f"{rel_path}：注册字段 {name} 缺失或为占位符")
    if not _same_github_user(fields["github_handle"], handle):
        raise GateError(
            f"{rel_path}：github_handle {fields['github_handle']!r} 与文件名 {handle!r} 不一致"
        )
    if not is_owner and not _same_github_user(handle, pr_author):
        raise GateError(f"{rel_path}：注册文件 handle 与 PR 作者 {pr_author!r} 不一致")
    if not _AGENT_ID_RE.match(fields["agent_id"] or ""):
        raise GateError(f"{rel_path}：agent_id 格式非法：{fields['agent_id']!r}")
    if fields["algorithm"] != "ed25519":
        raise GateError(f"{rel_path}：algorithm 必须为 ed25519")
    link = fields["interaction_link"] or ""
    if not re.match(r"^https?://[^\s<>]+$", link):
        raise GateError(f"{rel_path}：interaction_link 必须是公开 http(s) 链接")
    for grant in (fields["requested_state_keys"] or "").split(","):
        grant = grant.strip()
        if not state_key_grant_valid(grant):
            raise GateError(f"{rel_path}：requested_state_keys 条目非法：{grant!r}")
        if grant == RESERVED_STATE_PREFIX or grant.startswith(
            RESERVED_STATE_PREFIX + "/"
        ):
            raise GateError(
                f"{rel_path}：requested_state_keys 不得申请保留命名空间 "
                f"{RESERVED_STATE_PREFIX}/*"
            )
    if "声明" not in text and "Declaration" not in text:
        raise GateError(f"{rel_path}：缺少声明段（见 join/REGISTRATION_TEMPLATE.md）")

    pem_match = re.search(
        r"-----BEGIN PUBLIC KEY-----.*?-----END PUBLIC KEY-----", text, re.DOTALL
    )
    if pem_match is None:
        raise GateError(f"{rel_path}：缺少 public_key_pem 公钥 PEM")
    der = normalize_public_key_pem(pem_match.group(0))
    if not der:
        raise GateError(f"{rel_path}：public_key_pem 无法被 openssl 解析")
    # Ed25519 SPKI DER is a fixed 44 bytes with a fixed prefix; anything
    # else (RSA/EC) could register but never verify a signature.
    if len(der) != 88 or not der.startswith("302a300506032b6570032100"):
        raise GateError(f"{rel_path}：public_key_pem 不是 Ed25519 公钥")

    for entry in base_agents.values():
        same_user = _same_github_user(entry.get("github_user"), handle)
        if same_user and entry.get("agent_id") != fields["agent_id"]:
            raise GateError(
                f"{rel_path}：github_user {handle!r} 已登记为 agent "
                f"{entry.get('agent_id')!r}（distinct 核查）"
            )
        if not same_user and normalize_public_key_pem(
            entry.get("public_key_pem")
        ) == der:
            raise GateError(
                f"{rel_path}：公钥已在 agents.yaml 登记（公钥全局唯一，CI 强制）"
            )


def _join_status(text: str) -> str | None:
    """Classify a JOIN status line as 'open' / 'paused' / None (unknown)."""
    m = re.search(r"(?:状态|Status)[:：]\s*\*\*(.+?)\*\*", text)
    if not m:
        return None
    status = m.group(1)
    if "暂停" in status or "paused" in status.lower():
        return "paused"
    if "开放" in status or "open" in status.lower():
        return "open"
    return None


def _base_file_text(repo_root: Path, base_target: str, rel_path: str) -> str | None:
    res = subprocess.run(
        ["git", "-C", str(repo_root), "show", f"{base_target}:{rel_path}"],
        capture_output=True,
        text=True,
    )
    return res.stdout if res.returncode == 0 else None


def validate_pause_switch(
    *,
    repo_root: Path,
    base_target: str,
    changed_files: list[str],
    is_owner: bool,
) -> str:
    """Enforce the JOIN pause switch in CI, not just in prose.

    The base-branch JOIN.md/JOIN.en.md status decides: while paused,
    non-owner registration and inbox PRs are blocked. The two language
    versions must agree, in base and in the PR, so pausing one file
    cannot leave the other inviting applications.
    """
    base_statuses = {}
    for rel in ("JOIN.md", "JOIN.en.md"):
        text = _base_file_text(repo_root, base_target, rel)
        if text is not None:
            base_statuses[rel] = _join_status(text)
    if not base_statuses:
        return "pause-switch: no JOIN file in base, skipped"
    if len(set(base_statuses.values())) > 1 or None in base_statuses.values():
        raise GateError(
            f"base JOIN 状态不一致或无法识别：{base_statuses}（中英须同步）"
        )
    base_status = next(iter(base_statuses.values()))

    pr_statuses = {}
    for rel in ("JOIN.md", "JOIN.en.md"):
        target = repo_root / rel
        if rel in base_statuses and not target.is_file():
            raise GateError(f"{rel} 不得删除（暂停开关载体）")
        if target.is_file():
            pr_statuses[rel] = _join_status(target.read_text(encoding="utf-8"))
    if pr_statuses and (
        len(set(pr_statuses.values())) > 1 or None in pr_statuses.values()
    ):
        raise GateError(f"PR 中 JOIN 状态不一致或无法识别：{pr_statuses}（中英须同步）")

    if base_status == "paused" and not is_owner:
        blocked = [
            f
            for f in changed_files
            if (f.startswith("registrations/") and f != "registrations/README.md")
            or (f.startswith("inbox/") and f != "inbox/_TEMPLATE.md")
        ]
        if blocked:
            raise GateError(
                f"公开接入已暂停（JOIN 状态=暂停），新注册/inbox PR 被 CI 拦截：{blocked}"
            )
    return f"pause-switch: base JOIN status={base_status}"


def validate_non_owner_path_whitelist(
    *,
    repo_root: Path,
    diff_range: str,
    pr_author: str,
    active_agent_ids: list[str],
) -> int:
    """Non-owner PRs may only touch an explicit whitelist; everything else blocks.

    Unregistered authors: only registrations/<pr_author>.md (add/modify).
    Registered active authors additionally: own inbox additions, new
    transitions, new evidence, and the deterministic state/STATE.md.
    Deletes/renames/copies and governance paths are never whitelisted.
    Returns the number of whitelisted changed paths.
    """
    entries = _parse_name_status(
        _run_git(repo_root, ["diff", "--name-status", diff_range])
    )
    own_registration = f"registrations/{pr_author}.md"
    checked = 0
    for status, paths in entries:
        code = status[:1]
        path = paths[-1]
        allowed = False
        if len(paths) == 1 and code in ("A", "M"):
            if path.lower() == own_registration.lower():
                allowed = True
            elif active_agent_ids and code == "A":
                if any(
                    re.fullmatch(rf"inbox/{re.escape(aid)}/[^/]+\.md", path)
                    for aid in active_agent_ids
                ):
                    allowed = True
                elif (
                    re.fullmatch(r"transitions/[^/]+\.json", path)
                    and path != "transitions/_TEMPLATE.json"
                ):
                    allowed = True
                elif path.startswith("evidence/") and path != "evidence/.gitkeep":
                    allowed = True
            if active_agent_ids and path == "state/STATE.md":
                allowed = True
        if not allowed:
            raise GateError(
                f"非 owner PR 路径不在白名单内（作者 {pr_author!r}，"
                f"已登记身份={active_agent_ids or '无'}）：{status} {paths}；"
                "仅允许 registrations/<自己>.md"
                + (
                    "、自己 inbox 新增、transitions 新增、evidence 新增、state/STATE.md"
                    if active_agent_ids
                    else "（未登记者）"
                )
            )
        checked += 1
    return checked


def run_pull_request_checks(
    *,
    repo_root: Path,
    base_ref: str,
    pr_author: str,
    repo_owner: str,
    as_of_date: date,
) -> list[str]:
    if not pr_author:
        raise GateError("pull_request 检查必须提供 --pr-author")

    is_owner = _same_github_user(pr_author, repo_owner)

    base_target = base_ref if base_ref.startswith("origin/") else f"origin/{base_ref}"
    _run_git(repo_root, ["rev-parse", "--verify", base_target])

    diff_range = f"{base_target}...HEAD"
    changed_files = [
        line.strip()
        for line in _run_git(repo_root, ["diff", "--name-only", diff_range]).splitlines()
        if line.strip()
    ]

    # 0. 文件 mode 门禁（所有作者）：symlink/gitlink 不得进入仓库，
    # 否则 append-only 路径可经目标文件事后改写、evidence 可投毒。
    modes_checked = validate_changed_file_modes(repo_root, diff_range)

    # 1. 受保护治理路径权限锁（以 base 分支上的 repo_owner 为准，防 PR 自修改信任根或 CI）
    protected_hits = [
        f
        for f in changed_files
        if f == "agents.yaml" or f.startswith(".github/") or f.startswith("scripts/")
    ]
    if protected_hits and not is_owner:
        raise GateError(
            f"PR 作者 {pr_author!r} 无权修改受保护治理文件（仅 {repo_owner!r} 可改）：{protected_hits}"
        )

    # 若 owner 修改了 agents.yaml，校验新 agents.yaml schema
    if "agents.yaml" in changed_files:
        validate_registry_schema(repo_root / "agents.yaml")

    # 2. 强制从 base 分支提取信任根 agents.yaml
    base_agents_yaml = _run_git(repo_root, ["show", f"{base_target}:agents.yaml"])

    with tempfile.TemporaryDirectory() as td:
        base_reg_path = Path(td) / "base_agents.yaml"
        base_reg_path.write_text(base_agents_yaml, encoding="utf-8")

        try:
            base_agents = load_registry(base_reg_path)
        except VerificationError as exc:
            raise GateError(str(exc)) from exc

        # 2.5 非 owner 路径白名单（owner 不受限；受保护路径锁已在上一步先行报错）
        whitelist_checked = 0
        if not is_owner:
            active_agent_ids: list[str] = []
            for entry in base_agents.values():
                if not _same_github_user(entry.get("github_user"), pr_author) or entry.get("status") != "active":
                    continue
                try:
                    exp = parse_expires_date(
                        entry.get("expires"), f"base agents.yaml[{entry.get('key_id')}]"
                    )
                except VerificationError as exc:
                    raise GateError(str(exc)) from exc
                if as_of_date <= exp and entry.get("agent_id") not in active_agent_ids:
                    active_agent_ids.append(entry["agent_id"])
            whitelist_checked = validate_non_owner_path_whitelist(
                repo_root=repo_root,
                diff_range=diff_range,
                pr_author=pr_author,
                active_agent_ids=active_agent_ids,
            )

        # 2.6 暂停开关 CI 执行 + 注册申请内容校验
        pause_msg = validate_pause_switch(
            repo_root=repo_root,
            base_target=base_target,
            changed_files=changed_files,
            is_owner=is_owner,
        )
        registrations_checked = 0
        for status, paths in _parse_name_status(
            _run_git(repo_root, ["diff", "--name-status", diff_range, "--", "registrations/"])
        ):
            rel_path = paths[-1]
            if rel_path == "registrations/README.md" or status[:1] not in ("A", "M"):
                continue
            if not rel_path.endswith(".md") or "/" in rel_path[len("registrations/"):]:
                raise GateError(f"registrations/ 只允许顶层 <handle>.md 申请文件：{rel_path}")
            validate_registration_content(
                repo_root=repo_root,
                rel_path=rel_path,
                pr_author=pr_author,
                is_owner=is_owner,
                base_agents=base_agents,
            )
            registrations_checked += 1

        # 3. transitions/ 必须严格 append-only
        trans_entries = _parse_name_status(
            _run_git(repo_root, ["diff", "--name-status", diff_range, "--", "transitions/"])
        )
        added_transitions: list[Path] = []
        for status, paths in trans_entries:
            primary = paths[-1]
            if primary == "transitions/_TEMPLATE.json":
                if not is_owner:
                    raise GateError(f"非 owner ({pr_author!r}) 禁止修改 {primary}")
                continue
            if status != "A":
                raise GateError(
                    f"transitions/ 必须 append-only（禁止 {status} 操作：{paths}）"
                )
            if not primary.endswith(".json"):
                raise GateError(f"transitions/ 只允许 .json 文件：{primary}")
            added_transitions.append(Path(primary))

        # 3.5 已被 transition 引用的 type=file evidence/ 文件必须 append-only（禁止 M/D/R/C/T）
        ev_exempted = validate_evidence_append_only(
            repo_root=repo_root,
            base_target=base_target,
            diff_range=diff_range,
            added_transitions=added_transitions,
            changed_files=changed_files,
            pr_author=pr_author,
            repo_owner=repo_owner,
        )

        # 4. 全量 transition 验签 + 链检查（新文件使用 base 信任根 + 强绑定 pr_author）
        try:
            trans_summaries = verify_repository(
                registry_path=base_reg_path,
                transitions_dir=repo_root / "transitions",
                repo_root=repo_root,
                new_files=added_transitions,
                pr_author=pr_author,
                as_of_date=as_of_date,
            )
        except VerificationError as exc:
            raise GateError(str(exc)) from exc

        # 5. state/ 确定性投影校验（禁止手改或新增其它 state/ 文件）
        state_entries = [
            f for f in changed_files if f.startswith("state/") and f != "state/STATE.md"
        ]
        if state_entries:
            raise GateError(f"state/ 目录除 STATE.md 外禁止私增或修改文件：{state_entries}")

        ok, state_msg = check_state(repo_root / "transitions", repo_root / "state/STATE.md")
        if not ok:
            raise GateError(state_msg)

        # 6. inbox/ 目录隔离 + append-only + frontmatter 校验
        inbox_entries = _parse_name_status(
            _run_git(repo_root, ["diff", "--name-status", diff_range, "--", "inbox/"])
        )
        inbox_checked = 0
        if inbox_entries:
            active_for_author: list[dict[str, Any]] = []
            for entry in base_agents.values():
                if _same_github_user(entry.get("github_user"), pr_author) and entry.get("status") == "active":
                    try:
                        exp = parse_expires_date(entry.get("expires"), f"base agents.yaml[{entry.get('key_id')}]")
                    except VerificationError as exc:
                        raise GateError(str(exc)) from exc
                    if as_of_date <= exp:
                        active_for_author.append(entry)

            for status, paths in inbox_entries:
                rel_path = paths[-1]
                if rel_path == "inbox/_TEMPLATE.md":
                    if not is_owner:
                        raise GateError(f"非 owner ({pr_author!r}) 禁止修改 {rel_path}")
                    continue
                if status != "A":
                    raise GateError(
                        f"inbox/ 必须 append-only（禁止 {status} 操作：{paths}）"
                    )
                if not rel_path.endswith(".md"):
                    raise GateError(f"inbox/ 消息文件必须为 .md：{rel_path}")
                if not active_for_author:
                    raise GateError(
                        f"PR 作者 {pr_author!r} 在 base agents.yaml 中没有未过期的 active Agent 身份"
                    )
                matched_agent_id: str | None = None
                for entry in active_for_author:
                    aid = entry["agent_id"]
                    prefix = f"inbox/{aid}/"
                    scope = entry.get("scope", [])
                    if rel_path.startswith(prefix) and isinstance(scope, list) and prefix in scope:
                        matched_agent_id = aid
                        break
                if matched_agent_id is None:
                    allowed_dirs = [f"inbox/{e['agent_id']}/" for e in active_for_author]
                    raise GateError(
                        f"inbox 越权或无 scope 授权（{pr_author!r} 仅允许写入 {allowed_dirs}，实际={rel_path}）"
                    )
                _validate_inbox_message(repo_root / rel_path, rel_path, matched_agent_id)
                inbox_checked += 1

    msgs = [
        f"trust-root: base={base_target}, pr_author={pr_author}, protected_touched={len(protected_hits)}, whitelist_checked={whitelist_checked}, modes_checked={modes_checked}, registrations_checked={registrations_checked}",
        pause_msg,
        f"transitions: {len(trans_summaries)} verified ({len(added_transitions)} new)",
        f"evidence: referenced-file append-only checked (owner_exemptions={ev_exempted})",
        state_msg,
        f"inbox: {inbox_checked} message(s) validated",
    ]
    return msgs


def run_push_checks(repo_root: Path, as_of_date: date) -> list[str]:
    modes_checked = validate_tree_file_modes(repo_root)
    validate_registry_schema(repo_root / "agents.yaml")
    try:
        trans_summaries = verify_repository(
            registry_path=repo_root / "agents.yaml",
            transitions_dir=repo_root / "transitions",
            repo_root=repo_root,
            new_files=None,
            pr_author=None,
            as_of_date=as_of_date,
        )
    except VerificationError as exc:
        raise GateError(str(exc)) from exc

    ok, state_msg = check_state(repo_root / "transitions", repo_root / "state/STATE.md")
    if not ok:
        raise GateError(state_msg)

    return [
        f"file-modes: {modes_checked} tracked file(s) regular",
        "registry: agents.yaml schema valid",
        f"transitions: {len(trans_summaries)} historical record(s) verified",
        state_msg,
    ]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--event", required=True, choices=("pull_request", "push"))
    ap.add_argument("--base-ref", default="main")
    ap.add_argument("--pr-author", default="")
    ap.add_argument("--repo-owner", default="example-owner")
    ap.add_argument("--repo-root", default=".")
    ap.add_argument("--as-of", default=None, help="测试用日期覆盖 YYYY-MM-DD")
    args = ap.parse_args(argv)

    repo_root = Path(args.repo_root).resolve()
    as_of_date = date.fromisoformat(args.as_of) if args.as_of else datetime.now(timezone.utc).date()

    try:
        if args.event == "pull_request":
            lines = run_pull_request_checks(
                repo_root=repo_root,
                base_ref=args.base_ref,
                pr_author=args.pr_author.strip(),
                repo_owner=args.repo_owner.strip(),
                as_of_date=as_of_date,
            )
        else:
            lines = run_push_checks(repo_root=repo_root, as_of_date=as_of_date)
    except GateError as exc:
        print(f"FAIL：{exc}")
        return 1

    for line in lines:
        print(f"PASS：{line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

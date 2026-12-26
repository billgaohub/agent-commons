#!/usr/bin/env python3
"""agent-commons 协议安全、状态投影与 CI 门禁测试集（零私钥入库）。"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import ci_check  # noqa: E402
from canonical import canonical_bytes, transition_digest  # noqa: E402
from render_state import render_state_markdown  # noqa: E402


def _gen_ed25519_keypair(directory: Path, name: str) -> tuple[Path, str]:
    priv = directory / f"{name}.key"
    pub = directory / f"{name}.pub.pem"
    subprocess.run(
        ["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(priv)],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["openssl", "pkey", "-in", str(priv), "-pubout", "-out", str(pub)],
        check=True,
        capture_output=True,
        text=True,
    )
    return priv, pub.read_text(encoding="utf-8")


def _pem_padding_bit_variant(pem: str) -> str:
    """Same key, different PEM text: flip an unused base64 padding bit.

    The final base64 char before '=' carries unused low bits, so flipping
    one changes the text but parses to the identical DER key.
    """
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    lines = [line for line in pem.splitlines() if line and "-----" not in line]
    body = "".join(lines)
    idx = len(body.rstrip("=")) - 1
    variant = body[:idx] + alphabet[alphabet.index(body[idx]) ^ 1] + body[idx + 1 :]
    assert variant != body
    return pem.replace(body, variant)


def _write_registry(path: Path, entries: list[dict]) -> None:
    import yaml

    path.write_text(yaml.safe_dump({"agents": entries}, sort_keys=False, allow_unicode=True), encoding="utf-8")


def _make_agent_entry(
    *,
    agent_id: str,
    github_user: str,
    key_id: str,
    pub_pem: str,
    scope: list[str] | None = None,
    expires: str = "2027-01-01",
    status: str = "active",
    state_keys: list[str] | None = None,
    role: str | None = None,
) -> dict:
    entry = {
        "agent_id": agent_id,
        "github_user": github_user,
        "key_id": key_id,
        "algorithm": "ed25519",
        "public_key_pem": pub_pem,
        "scope": scope if scope is not None else [f"inbox/{agent_id}/", "transitions/"],
        "expires": expires,
        "status": status,
    }
    # Default grant covers the pilot/* keys used across the suite; pass []
    # explicitly to exercise the mandatory/default-deny path.
    entry["state_keys"] = state_keys if state_keys is not None else ["pilot/*"]
    if role is not None:
        entry["role"] = role
    return entry


def _make_transition(
    *,
    tid: str,
    agent: str,
    key_id: str,
    state_key: str,
    state_value: object,
    version: int,
    supersedes: str = "",
    verdict: str = "VERIFIED_CHANGE",
    evidence_locator: str = "evidence/e1.txt",
    evidence_sha256: str = "",
    observed_at: str = "2026-11-24T12:00:00+08:00",
    verified_by: str | None = None,
) -> dict:
    return {
        "protocol": "agent-os/world-state-transition",
        "protocol_version": "0.1",
        "transition_id": tid,
        "supersedes": supersedes,
        "identity": {"agent": agent, "key_id": key_id},
        "signature": {"algorithm": "ed25519", "value": ""},
        "observed_at": observed_at,
        "claim": {
            "agent": agent,
            "statement": f"Update {state_key} to v{version}",
            "target": state_key,
            "intervention": "automated protocol test",
        },
        "evidence": [
            {
                "type": "file",
                "locator": evidence_locator,
                "sha256": evidence_sha256,
                "observed_at": observed_at,
            }
        ],
        "verification": {
            "verdict": verdict,
            "gate_version": "world-change-gate/2026-09-20",
            "verified_by": verified_by or agent,
            "before": "prev",
            "after": "next",
            "attribution": "direct test transition",
            "durability": "committed in git",
        },
        "state": {
            "key": state_key,
            "value": state_value,
            "version": version,
            "previous_version": version - 1,
        },
        "receipt": {
            "id": f"receipt-{tid}",
            "transition_id": tid,
            "summary": f"{state_key} -> v{version}",
            "verified_by": verified_by or agent,
            "evidence_refs": [evidence_sha256] if evidence_sha256 else [],
        },
        "permissions": "reserved:v0.2",
        "event": "reserved:v0.3",
    }


def _sign_file(priv_key: Path, json_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["python3", str(SCRIPTS_DIR / "sign.py"), "--key", str(priv_key), "--in", str(json_path)],
        capture_output=True,
        text=True,
    )


def _attest_file(priv_key: Path, json_path: Path, agent_id: str, key_id: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "python3", str(SCRIPTS_DIR / "sign.py"), "--attest",
            "--agent-id", agent_id, "--key-id", key_id,
            "--key", str(priv_key), "--in", str(json_path),
            "--attested-at", "2026-11-24T13:00:00+08:00",
        ],
        capture_output=True,
        text=True,
    )


def _verify_cli(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["python3", str(SCRIPTS_DIR / "verify.py"), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )


def _render_cli(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["python3", str(SCRIPTS_DIR / "render_state.py"), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )


def _ci_cli(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["python3", str(SCRIPTS_DIR / "ci_check.py"), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )


def _git(cwd: Path, args: list[str]) -> str:
    res = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout


class CanonicalTests(unittest.TestCase):
    def test_utf16be_sort_and_signature_algorithm_bound(self) -> None:
        # U+10000 in UTF-8 is F0 90 80 80, in UTF-16-BE is D8 00 DC 00 (< E0 00)
        # UTF-16-BE puts \U00010000 BEFORE \uE000; UTF-8 code-point puts \uE000 first.
        env = {
            "signature": {"algorithm": "ed25519", "value": "ignored"},
            "\uE000": 1,
            "\U00010000": 2,
        }
        raw = canonical_bytes(env).decode("utf-8")
        self.assertLess(raw.index('"signature"'), raw.index('"\U00010000"'))
        self.assertLess(raw.index('"\U00010000"'), raw.index('"\uE000"'))
        self.assertIn('"algorithm":"ed25519"', raw)
        self.assertNotIn("ignored", raw)

    def test_floats_forbidden(self) -> None:
        env = {
            "signature": {"algorithm": "ed25519", "value": ""},
            "state": {"value": 1.5},
        }
        with self.assertRaises(ValueError):
            canonical_bytes(env)


class VerifyAndProjectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.td_obj = tempfile.TemporaryDirectory()
        self.root = Path(self.td_obj.name)
        (self.root / "transitions").mkdir()
        (self.root / "evidence").mkdir()
        (self.root / "state").mkdir()
        (self.root / "inbox" / "m").mkdir(parents=True)
        (self.root / "inbox" / "other").mkdir(parents=True)

        self.keys_dir = self.root / "_keys"
        self.keys_dir.mkdir()
        self.m_priv, self.m_pub = _gen_ed25519_keypair(self.keys_dir, "m")
        self.o_priv, self.o_pub = _gen_ed25519_keypair(self.keys_dir, "other")

        self.ev1 = self.root / "evidence" / "e1.txt"
        self.ev1.write_text("evidence payload v1\n", encoding="utf-8")
        self.ev1_sha = hashlib.sha256(self.ev1.read_bytes()).hexdigest()

        self.ev2 = self.root / "evidence" / "e2.txt"
        self.ev2.write_text("evidence payload v2\n", encoding="utf-8")
        self.ev2_sha = hashlib.sha256(self.ev2.read_bytes()).hexdigest()

        _write_registry(
            self.root / "agents.yaml",
            [
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                _make_agent_entry(agent_id="other", github_user="partner", key_id="other-2026-01", pub_pem=self.o_pub),
            ],
        )

    def tearDown(self) -> None:
        self.td_obj.cleanup()

    def _create_signed_v1_v2(self) -> tuple[Path, Path]:
        t1_path = self.root / "transitions" / "t1.json"
        t1 = _make_transition(
            tid="t-001",
            agent="m",
            key_id="m-2026-01",
            state_key="pilot/topic-1",
            state_value="accepted-v1",
            version=1,
            evidence_locator="evidence/e1.txt",
            evidence_sha256=self.ev1_sha,
            verified_by="other",
        )
        t1_path.write_text(json.dumps(t1), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t1_path).returncode, 0)
        self.assertEqual(_attest_file(self.o_priv, t1_path, "other", "other-2026-01").returncode, 0)

        t2_path = self.root / "transitions" / "t2.json"
        t2 = _make_transition(
            tid="t-002",
            agent="other",
            key_id="other-2026-01",
            state_key="pilot/topic-1",
            state_value="accepted-v2",
            version=2,
            supersedes="t-001",
            verdict="VERIFIED_NO_CHANGE",
            evidence_locator="evidence/e2.txt",
            evidence_sha256=self.ev2_sha,
            verified_by="m",
        )
        t2_path.write_text(json.dumps(t2), encoding="utf-8")
        self.assertEqual(_sign_file(self.o_priv, t2_path).returncode, 0)
        self.assertEqual(_attest_file(self.m_priv, t2_path, "m", "m-2026-01").returncode, 0)
        return t1_path, t2_path

    def test_positive_chain_projection_and_inconclusive(self) -> None:
        _t1, t2 = self._create_signed_v1_v2()
        res = _verify_cli(["--all", "--as-of", "2026-11-24"], self.root)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

        # Adding INCONCLUSIVE v3 supersedes t-002 must NOT overwrite v2 active state
        t3_path = self.root / "transitions" / "t3.json"
        t3 = _make_transition(
            tid="t-003",
            agent="m",
            key_id="m-2026-01",
            state_key="pilot/topic-1",
            state_value="inconclusive-v3",
            version=3,
            supersedes="t-002",
            verdict="INCONCLUSIVE",
            evidence_locator="evidence/e2.txt",
            evidence_sha256=self.ev2_sha,
        )
        t3_path.write_text(json.dumps(t3), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t3_path).returncode, 0)

        self.assertEqual(_verify_cli(["--as-of", "2026-11-24", str(t3_path)], self.root).returncode, 0)
        self.assertEqual(_render_cli([], self.root).returncode, 0)
        state_md = (self.root / "state" / "STATE.md").read_text(encoding="utf-8")
        self.assertIn("accepted-v2", state_md)
        self.assertIn("t-002", state_md)
        self.assertNotIn("inconclusive-v3", state_md)
        self.assertEqual(_render_cli(["--check"], self.root).returncode, 0)
        self.assertEqual(t2.name, "t2.json")

    def test_external_github_blob_cannot_support_verified_but_inconclusive_ok(self) -> None:
        # External github-blob is format-checked only (not recomputed):
        # it cannot alone support a new VERIFIED transition.
        t_path = self.root / "transitions" / "t_blob.json"
        blob_sha = "a" * 40
        blob_url = f"https://github.com/example-owner/agent-commons/blob/{'b' * 40}/README.md"

        def build(verdict: str) -> dict:
            t = _make_transition(
                tid="t-blob-1",
                agent="m",
                key_id="m-2026-01",
                state_key="pilot/blob-test",
                state_value="ok",
                version=1,
                verdict=verdict,
                verified_by="other",
            )
            t["evidence"] = [
                {
                    "type": "github-blob",
                    "commit": "b" * 40,
                    "locator": blob_url,
                    "sha256": blob_sha,
                    "observed_at": "2026-11-24T12:00:00+08:00",
                }
            ]
            t["receipt"]["evidence_refs"] = [blob_url]
            return t

        t_path.write_text(json.dumps(build("VERIFIED_CHANGE")), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t_path).returncode, 0)
        self.assertEqual(_attest_file(self.o_priv, t_path, "other", "other-2026-01").returncode, 0)
        res_verified = _verify_cli(["--as-of", "2026-11-24", str(t_path)], self.root)
        self.assertEqual(res_verified.returncode, 1)
        self.assertIn("不能支撑 VERIFIED", res_verified.stdout)

        # Same unverified external reference is allowed for INCONCLUSIVE.
        t_path.write_text(json.dumps(build("INCONCLUSIVE")), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t_path).returncode, 0)
        res_inc = _verify_cli(["--as-of", "2026-11-24", str(t_path)], self.root)
        self.assertEqual(res_inc.returncode, 0, res_inc.stdout)

        # Invalid github-blob URL still fails format validation.
        t_bad = build("INCONCLUSIVE")
        t_bad["evidence"][0]["locator"] = "https://example.com/not-github"
        t_bad["receipt"]["evidence_refs"] = ["https://example.com/not-github"]
        t_path.write_text(json.dumps(t_bad), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t_path).returncode, 0)
        res_bad = _verify_cli(["--as-of", "2026-11-24", str(t_path)], self.root)
        self.assertEqual(res_bad.returncode, 1)
        self.assertIn("GitHub blob URL", res_bad.stdout)

    def test_github_blob_ref_binding_rules(self) -> None:
        t_path = self.root / "transitions" / "t_blob_bind.json"
        full_commit = "b" * 40
        short_commit = "b" * 7
        blob_sha = "a" * 40

        def run_case(commit_val: str, locator_val: str) -> subprocess.CompletedProcess[str]:
            env = _make_transition(
                tid="t-blob-bind",
                agent="m",
                key_id="m-2026-01",
                state_key="pilot/blob-bind",
                state_value="ok",
                version=1,
                verdict="INCONCLUSIVE",
            )
            env["evidence"] = [
                {
                    "type": "github-blob",
                    "commit": commit_val,
                    "locator": locator_val,
                    "sha256": blob_sha,
                    "observed_at": "2026-11-24T12:00:00+08:00",
                }
            ]
            env["receipt"]["evidence_refs"] = [locator_val]
            t_path.write_text(json.dumps(env), encoding="utf-8")
            self.assertEqual(_sign_file(self.m_priv, t_path).returncode, 0)
            return _verify_cli(["--as-of", "2026-11-24", str(t_path)], self.root)

        # 7-char short commit prefix matching 40-char locator ref passes
        ok_short = run_case(short_commit, f"https://github.com/example-owner/agent-commons/blob/{full_commit}/README.md")
        self.assertEqual(ok_short.returncode, 0, ok_short.stdout)

        # Mutable branch ref fails
        bad_branch = run_case(full_commit, "https://github.com/example-owner/agent-commons/blob/main/README.md")
        self.assertEqual(bad_branch.returncode, 1)
        self.assertIn("未绑定到 commit", bad_branch.stdout)

        # Mismatched 40-char commit fails
        bad_mismatch = run_case(full_commit, f"https://github.com/example-owner/agent-commons/blob/{'c' * 40}/README.md")
        self.assertEqual(bad_mismatch.returncode, 1)
        self.assertIn("未绑定到 commit", bad_mismatch.stdout)

    def test_github_blob_same_repo_git_object_and_shallow_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            origin_dir = Path(td) / "origin"
            origin_dir.mkdir()
            _git(origin_dir, ["init", "-b", "main"])
            _git(origin_dir, ["config", "user.email", "test@example.com"])
            _git(origin_dir, ["config", "user.name", "Test"])
            (origin_dir / "transitions").mkdir()
            (origin_dir / "state").mkdir()

            sample = origin_dir / "sample.txt"
            sample.write_text("v1 payload\n", encoding="utf-8")
            _git(origin_dir, ["add", "."])
            _git(origin_dir, ["commit", "-m", "c1"])
            c1_sha = _git(origin_dir, ["rev-parse", "HEAD"]).strip()
            c1_blob_sha = _git(origin_dir, ["rev-parse", f"{c1_sha}:sample.txt"]).strip()
            c1_content_sha256 = hashlib.sha256(b"v1 payload\n").hexdigest()

            (origin_dir / "extra.txt").write_text("v2\n", encoding="utf-8")
            _git(origin_dir, ["add", "extra.txt"])
            _git(origin_dir, ["commit", "-m", "c2"])

            work_dir = Path(td) / "work"
            _git(Path(td), ["clone", str(origin_dir), str(work_dir)])
            _git(work_dir, ["remote", "set-url", "origin", "https://github.com/example-owner/agent-commons.git"])
            _write_registry(
                work_dir / "agents.yaml",
                [
                    _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                    _make_agent_entry(agent_id="other", github_user="partner", key_id="other-2026-01", pub_pem=self.o_pub),
                ],
            )

            def run_in(
                repo: Path, locator: str, sha_val: str, verdict: str = "VERIFIED_CHANGE"
            ) -> subprocess.CompletedProcess[str]:
                tp = repo / "transitions" / "t_git_blob.json"
                tp.parent.mkdir(parents=True, exist_ok=True)
                env = _make_transition(
                    tid="t-git-blob",
                    agent="m",
                    key_id="m-2026-01",
                    state_key="pilot/git-blob",
                    state_value="ok",
                    version=1,
                    verdict=verdict,
                    verified_by="other",
                )
                env["evidence"] = [
                    {
                        "type": "github-blob",
                        "commit": c1_sha,
                        "locator": locator,
                        "sha256": sha_val,
                        "observed_at": "2026-11-24T12:00:00+08:00",
                    }
                ]
                env["receipt"]["evidence_refs"] = [locator]
                tp.write_text(json.dumps(env), encoding="utf-8")
                self.assertEqual(_sign_file(self.m_priv, tp).returncode, 0)
                if verdict.startswith("VERIFIED"):
                    self.assertEqual(
                        _attest_file(self.o_priv, tp, "other", "other-2026-01").returncode, 0
                    )
                return _verify_cli(["--as-of", "2026-11-24", str(tp)], repo)

            locator_ok = f"https://github.com/example-owner/agent-commons/blob/{c1_sha}/sample.txt"
            self.assertEqual(run_in(work_dir, locator_ok, c1_blob_sha).returncode, 0)
            self.assertEqual(run_in(work_dir, locator_ok, c1_content_sha256).returncode, 0)

            res_bad_sha = run_in(work_dir, locator_ok, "f" * 40)
            self.assertEqual(res_bad_sha.returncode, 1)
            self.assertIn("blob SHA 不匹配", res_bad_sha.stdout)

            res_missing = run_in(
                work_dir,
                f"https://github.com/example-owner/agent-commons/blob/{c1_sha}/missing.txt",
                c1_blob_sha,
            )
            self.assertEqual(res_missing.returncode, 1)
            self.assertIn("本地 git 中不存在", res_missing.stdout)

            # External repo URL is syntactic only: cannot support VERIFIED.
            res_ext = run_in(
                work_dir,
                f"https://github.com/otherorg/otherrepo/blob/{c1_sha}/sample.txt",
                "f" * 40,
            )
            self.assertEqual(res_ext.returncode, 1)
            self.assertIn("不能支撑 VERIFIED", res_ext.stdout)

            # Shallow clone (--depth 1) gracefully skips local git check with a warning
            shallow_dir = Path(td) / "shallow"
            _git(Path(td), ["clone", "--depth", "1", f"file://{origin_dir}", str(shallow_dir)])
            _git(shallow_dir, ["remote", "set-url", "origin", "https://github.com/example-owner/agent-commons.git"])
            _write_registry(
                shallow_dir / "agents.yaml",
                [
                    _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                    _make_agent_entry(agent_id="other", github_user="partner", key_id="other-2026-01", pub_pem=self.o_pub),
                ],
            )
            res_shallow = run_in(shallow_dir, locator_ok, c1_blob_sha, verdict="INCONCLUSIVE")
            self.assertEqual(res_shallow.returncode, 0, res_shallow.stdout + res_shallow.stderr)
            self.assertIn("shallow git repository", res_shallow.stderr)

    def test_historical_revoked_key_passes_all_when_not_new(self) -> None:
        t1_path, _t2 = self._create_signed_v1_v2()
        _write_registry(
            self.root / "agents.yaml",
            [
                _make_agent_entry(
                    agent_id="m",
                    github_user="example-owner",
                    key_id="m-2026-01",
                    pub_pem=self.m_pub,
                    status="revoked",
                ),
                _make_agent_entry(agent_id="other", github_user="partner", key_id="other-2026-01", pub_pem=self.o_pub),
            ],
        )
        # Historical verification succeeds
        res_hist = _verify_cli(["--all", "--as-of", "2026-11-24"], self.root)
        self.assertEqual(res_hist.returncode, 0, res_hist.stdout)
        # But treating t1 as new fails because key is revoked
        res_new = _verify_cli(["--all", "--new-files", str(t1_path), "--as-of", "2026-11-24"], self.root)
        self.assertEqual(res_new.returncode, 1)
        self.assertIn("revoked", res_new.stdout)

    def test_negative_tampered_payload(self) -> None:
        t1_path, _ = self._create_signed_v1_v2()
        data = json.loads(t1_path.read_text(encoding="utf-8"))
        data["state"]["value"] = "tampered"
        t1_path.write_text(json.dumps(data), encoding="utf-8")
        res = _verify_cli(["--as-of", "2026-11-24", str(t1_path)], self.root)
        self.assertEqual(res.returncode, 1)
        self.assertIn("验签未通过", res.stdout)

    def test_negative_expired_key(self) -> None:
        _write_registry(
            self.root / "agents.yaml",
            [
                _make_agent_entry(
                    agent_id="m",
                    github_user="example-owner",
                    key_id="m-2026-01",
                    pub_pem=self.m_pub,
                    expires="2020-01-01",
                )
            ],
        )
        t1_path = self.root / "transitions" / "t1.json"
        t1 = _make_transition(
            tid="t-exp",
            agent="m",
            key_id="m-2026-01",
            state_key="pilot/topic-1",
            state_value="v1",
            version=1,
            evidence_locator="evidence/e1.txt",
            evidence_sha256=self.ev1_sha,
            verified_by="other",
        )
        t1_path.write_text(json.dumps(t1), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t1_path).returncode, 0)
        self.assertEqual(_attest_file(self.o_priv, t1_path, "other", "other-2026-01").returncode, 0)
        res = _verify_cli(["--as-of", "2026-11-24", str(t1_path)], self.root)
        self.assertEqual(res.returncode, 1)
        self.assertIn("有效期", res.stdout)

    def test_negative_pending_key(self) -> None:
        _write_registry(
            self.root / "agents.yaml",
            [
                _make_agent_entry(
                    agent_id="m",
                    github_user="example-owner",
                    key_id="m-2026-01",
                    pub_pem=self.m_pub,
                    status="pending",
                )
            ],
        )
        t1_path = self.root / "transitions" / "t1.json"
        t1 = _make_transition(
            tid="t-pend",
            agent="m",
            key_id="m-2026-01",
            state_key="pilot/topic-1",
            state_value="v1",
            version=1,
            evidence_locator="evidence/e1.txt",
            evidence_sha256=self.ev1_sha,
            verified_by="other",
        )
        t1_path.write_text(json.dumps(t1), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t1_path).returncode, 0)
        self.assertEqual(_attest_file(self.o_priv, t1_path, "other", "other-2026-01").returncode, 0)
        res = _verify_cli(["--as-of", "2026-11-24", str(t1_path)], self.root)
        self.assertEqual(res.returncode, 1)
        self.assertIn("pending", res.stdout)

    def test_negative_missing_scope_and_state_keys(self) -> None:
        _write_registry(
            self.root / "agents.yaml",
            [
                _make_agent_entry(
                    agent_id="m",
                    github_user="example-owner",
                    key_id="m-2026-01",
                    pub_pem=self.m_pub,
                    scope=["inbox/m/"],
                )
            ],
        )
        t1_path = self.root / "transitions" / "t1.json"
        t1 = _make_transition(
            tid="t-scope",
            agent="m",
            key_id="m-2026-01",
            state_key="pilot/topic-1",
            state_value="v1",
            version=1,
            evidence_locator="evidence/e1.txt",
            evidence_sha256=self.ev1_sha,
            verified_by="other",
        )
        t1_path.write_text(json.dumps(t1), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t1_path).returncode, 0)
        self.assertEqual(_attest_file(self.o_priv, t1_path, "other", "other-2026-01").returncode, 0)
        res = _verify_cli(["--as-of", "2026-11-24", str(t1_path)], self.root)
        self.assertEqual(res.returncode, 1)
        self.assertIn("transitions/", res.stdout)

        # Also verify state_keys restriction
        _write_registry(
            self.root / "agents.yaml",
            [
                _make_agent_entry(
                    agent_id="m",
                    github_user="example-owner",
                    key_id="m-2026-01",
                    pub_pem=self.m_pub,
                    state_keys=["pilot/allowed-only"],
                )
            ],
        )
        res2 = _verify_cli(["--as-of", "2026-11-24", str(t1_path)], self.root)
        self.assertEqual(res2.returncode, 1)
        self.assertIn("无权修改 state key", res2.stdout)

        # Missing/empty state_keys is default-deny, bare * is invalid.
        for bad_grants in ([], ["*"], ["pilot/**"]):
            entry = _make_agent_entry(
                agent_id="m",
                github_user="example-owner",
                key_id="m-2026-01",
                pub_pem=self.m_pub,
                state_keys=bad_grants,
            )
            if not bad_grants:
                entry.pop("state_keys")
            _write_registry(self.root / "agents.yaml", [entry])
            res_bad = _verify_cli(["--as-of", "2026-11-24", str(t1_path)], self.root)
            self.assertEqual(res_bad.returncode, 1, bad_grants)
            self.assertIn("state_keys", res_bad.stdout)

    def test_negative_evidence_failures(self) -> None:
        t1_path = self.root / "transitions" / "t1.json"

        # 1. Empty evidence
        t_empty = _make_transition(
            tid="t-ev0",
            agent="m",
            key_id="m-2026-01",
            state_key="pilot/topic-1",
            state_value="v1",
            version=1,
            evidence_locator="evidence/e1.txt",
            evidence_sha256=self.ev1_sha,
        )
        t_empty["evidence"] = []
        t1_path.write_text(json.dumps(t_empty), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t1_path).returncode, 0)
        res0 = _verify_cli(["--as-of", "2026-11-24", str(t1_path)], self.root)
        self.assertEqual(res0.returncode, 1)
        self.assertIn("evidence", res0.stdout)

        # 2. Wrong sha256
        t_badsha = _make_transition(
            tid="t-ev1",
            agent="m",
            key_id="m-2026-01",
            state_key="pilot/topic-1",
            state_value="v1",
            version=1,
            evidence_locator="evidence/e1.txt",
            evidence_sha256="0" * 64,
        )
        t1_path.write_text(json.dumps(t_badsha), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t1_path).returncode, 0)
        res1 = _verify_cli(["--as-of", "2026-11-24", str(t1_path)], self.root)
        self.assertEqual(res1.returncode, 1)
        self.assertIn("sha256 不匹配", res1.stdout)

        # 3. Path traversal
        (self.root / "outside.txt").write_text("secret\n", encoding="utf-8")
        t_trav = _make_transition(
            tid="t-ev2",
            agent="m",
            key_id="m-2026-01",
            state_key="pilot/topic-1",
            state_value="v1",
            version=1,
            evidence_locator="../outside.txt",
            evidence_sha256=hashlib.sha256(b"secret\n").hexdigest(),
        )
        t1_path.write_text(json.dumps(t_trav), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t1_path).returncode, 0)
        res2 = _verify_cli(["--as-of", "2026-11-24", str(t1_path)], self.root)
        self.assertEqual(res2.returncode, 1)
        self.assertIn("穿越", res2.stdout)

    def test_negative_chain_fake_supersedes_skipped_version_and_fork(self) -> None:
        t1_path, _t2 = self._create_signed_v1_v2()

        # Fake supersedes & skipped version
        t_bad_path = self.root / "transitions" / "t3.json"
        t_bad = _make_transition(
            tid="t-jump",
            agent="m",
            key_id="m-2026-01",
            state_key="pilot/topic-1",
            state_value="v99",
            version=99,
            supersedes="non-existent-id",
            evidence_locator="evidence/e1.txt",
            evidence_sha256=self.ev1_sha,
            verified_by="other",
        )
        t_bad_path.write_text(json.dumps(t_bad), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t_bad_path).returncode, 0)
        self.assertEqual(_attest_file(self.o_priv, t_bad_path, "other", "other-2026-01").returncode, 0)
        res = _verify_cli(["--as-of", "2026-11-24", str(t_bad_path)], self.root)
        self.assertEqual(res.returncode, 1)
        self.assertIn("不存在", res.stdout)

        # Forking supersedes (another transition superseding t-001)
        t_bad_path.unlink()
        t_fork_path = self.root / "transitions" / "t2b.json"
        t_fork = _make_transition(
            tid="t-fork",
            agent="m",
            key_id="m-2026-01",
            state_key="pilot/other-key",
            state_value="fork",
            version=2,
            supersedes="t-001",
            evidence_locator="evidence/e1.txt",
            evidence_sha256=self.ev1_sha,
            verified_by="other",
        )
        t_fork_path.write_text(json.dumps(t_fork), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t_fork_path).returncode, 0)
        self.assertEqual(_attest_file(self.o_priv, t_fork_path, "other", "other-2026-01").returncode, 0)
        res2 = _verify_cli(["--as-of", "2026-11-24", str(t_fork_path)], self.root)
        self.assertEqual(res2.returncode, 1)
        self.assertIn("分叉", res2.stdout)
        self.assertEqual(t1_path.name, "t1.json")

    def test_negative_pr_author_mismatch(self) -> None:
        t1_path, _ = self._create_signed_v1_v2()
        res = _verify_cli(
            ["--pr-author", "partner", "--as-of", "2026-11-24", str(t1_path)],
            self.root,
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("PR 作者", res.stdout)

    def test_pr_author_case_insensitive_match(self) -> None:
        t1_path, _ = self._create_signed_v1_v2()
        res_ok = _verify_cli(
            ["--pr-author", "Example-Owner", "--as-of", "2026-11-24", str(t1_path)],
            self.root,
        )
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)

        res_bad = _verify_cli(
            ["--pr-author", "Partner", "--as-of", "2026-11-24", str(t1_path)],
            self.root,
        )
        self.assertEqual(res_bad.returncode, 1)
        self.assertIn("PR 作者", res_bad.stdout)


    def _signed_verified(self, *, verified_by: str = "other", state_key: str = "pilot/topic-1") -> Path:
        t_path = self.root / "transitions" / "t_att.json"
        t = _make_transition(
            tid="t-att-1",
            agent="m",
            key_id="m-2026-01",
            state_key=state_key,
            state_value="v1",
            version=1,
            evidence_locator="evidence/e1.txt",
            evidence_sha256=self.ev1_sha,
            verified_by=verified_by,
        )
        t_path.write_text(json.dumps(t), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t_path).returncode, 0)
        return t_path

    def test_attestation_required_and_self_verification_blocked(self) -> None:
        # No attestation at all: verified_by string alone is not verification.
        t_path = self._signed_verified()
        res = _verify_cli(["--as-of", "2026-11-24", str(t_path)], self.root)
        self.assertEqual(res.returncode, 1)
        self.assertIn("attestation", res.stdout)

        # Self-attestation via sign.py is refused...
        t_self = self._signed_verified(verified_by="m")
        res_sign = _attest_file(self.m_priv, t_self, "m", "m-2026-01")
        self.assertEqual(res_sign.returncode, 2)
        self.assertIn("自验", res_sign.stderr)

        # ...and a hand-forged self attestation is blocked by verify.
        env = json.loads(t_self.read_text(encoding="utf-8"))
        env["attestation"] = {
            "attester_agent": "m",
            "attester_key_id": "m-2026-01",
            "transition_id": env["transition_id"],
            "verdict": "VERIFIED_CHANGE",
            "transition_digest": transition_digest(env),
            "attested_at": "2026-11-24T13:00:00+08:00",
            "signature": {"algorithm": "ed25519", "value": "AAAA"},
        }
        t_self.write_text(json.dumps(env), encoding="utf-8")
        res_self = _verify_cli(["--as-of", "2026-11-24", str(t_self)], self.root)
        self.assertEqual(res_self.returncode, 1)
        self.assertIn("自验", res_self.stdout)

    def test_attestation_unregistered_attester_and_forgery_blocked(self) -> None:
        # verified_by naming an unregistered ghost, with a forged attestation.
        t_path = self._signed_verified(verified_by="ghost")
        env = json.loads(t_path.read_text(encoding="utf-8"))
        env["attestation"] = {
            "attester_agent": "ghost",
            "attester_key_id": "ghost-2026-01",
            "transition_id": env["transition_id"],
            "verdict": "VERIFIED_CHANGE",
            "transition_digest": transition_digest(env),
            "attested_at": "2026-11-24T13:00:00+08:00",
            "signature": {"algorithm": "ed25519", "value": "AAAA"},
        }
        t_path.write_text(json.dumps(env), encoding="utf-8")
        res = _verify_cli(["--as-of", "2026-11-24", str(t_path)], self.root)
        self.assertEqual(res.returncode, 1)
        self.assertIn("不在注册表", res.stdout)

        # Valid attestation, then tamper attested_at: counter-signature fails.
        t_ok = self._signed_verified()
        self.assertEqual(_attest_file(self.o_priv, t_ok, "other", "other-2026-01").returncode, 0)
        self.assertEqual(_verify_cli(["--as-of", "2026-11-24", str(t_ok)], self.root).returncode, 0)
        env = json.loads(t_ok.read_text(encoding="utf-8"))
        env["attestation"]["attested_at"] = "2026-11-25T13:00:00+08:00"
        t_ok.write_text(json.dumps(env), encoding="utf-8")
        res_tamper = _verify_cli(["--as-of", "2026-11-24", str(t_ok)], self.root)
        self.assertEqual(res_tamper.returncode, 1)
        self.assertIn("counter-signature", res_tamper.stdout)

        # Digest mismatch: attestation not bound to this transition content.
        t_digest = self._signed_verified()
        self.assertEqual(_attest_file(self.o_priv, t_digest, "other", "other-2026-01").returncode, 0)
        env = json.loads(t_digest.read_text(encoding="utf-8"))
        env["attestation"]["transition_digest"] = "0" * 64
        t_digest.write_text(json.dumps(env), encoding="utf-8")
        res_digest = _verify_cli(["--as-of", "2026-11-24", str(t_digest)], self.root)
        self.assertEqual(res_digest.returncode, 1)
        self.assertIn("transition_digest 不匹配", res_digest.stdout)

    def test_attestation_same_github_user_or_same_pubkey_blocked(self) -> None:
        # Same person, two agent_ids, same github_user (case variant):
        # mutual attestation must not count as independent verification.
        _write_registry(
            self.root / "agents.yaml",
            [
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                _make_agent_entry(agent_id="other", github_user="Example-Owner", key_id="other-2026-01", pub_pem=self.o_pub),
            ],
        )
        t_same_user = self._signed_verified()
        self.assertEqual(_attest_file(self.o_priv, t_same_user, "other", "other-2026-01").returncode, 0)
        res = _verify_cli(["--as-of", "2026-11-24", str(t_same_user)], self.root)
        self.assertEqual(res.returncode, 1)
        self.assertIn("github_user 相同", res.stdout)

        # Different github_user but the attester registered the signer's
        # very public key: same key holder, blocked as self-verification.
        _write_registry(
            self.root / "agents.yaml",
            [
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                _make_agent_entry(agent_id="other", github_user="partner", key_id="other-2026-01", pub_pem=self.m_pub),
            ],
        )
        t_same_key = self._signed_verified()
        self.assertEqual(_attest_file(self.m_priv, t_same_key, "other", "other-2026-01").returncode, 0)
        res_key = _verify_cli(["--as-of", "2026-11-24", str(t_same_key)], self.root)
        self.assertEqual(res_key.returncode, 1)
        self.assertIn("公钥相同", res_key.stdout)

        # Same key disguised as a textual PEM variant (junk before the
        # BEGIN line): parsed-key comparison still blocks self-attestation.
        _write_registry(
            self.root / "agents.yaml",
            [
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                _make_agent_entry(
                    agent_id="other", github_user="partner", key_id="other-2026-01",
                    pub_pem="arbitrary leading text\n" + self.m_pub,
                ),
            ],
        )
        t_variant = self._signed_verified()
        self.assertEqual(_attest_file(self.m_priv, t_variant, "other", "other-2026-01").returncode, 0)
        res_variant = _verify_cli(["--as-of", "2026-11-24", str(t_variant)], self.root)
        self.assertEqual(res_variant.returncode, 1)
        self.assertIn("公钥相同", res_variant.stdout)

        # Distinct github_user and distinct key: normal path still passes.
        _write_registry(
            self.root / "agents.yaml",
            [
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                _make_agent_entry(agent_id="other", github_user="partner", key_id="other-2026-01", pub_pem=self.o_pub),
            ],
        )
        t_ok = self._signed_verified()
        self.assertEqual(_attest_file(self.o_priv, t_ok, "other", "other-2026-01").returncode, 0)
        res_ok = _verify_cli(["--as-of", "2026-11-24", str(t_ok)], self.root)
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout)

    def test_historical_state_keys_grandfathered_when_registry_predates_grants(self) -> None:
        self._create_signed_v1_v2()
        entries = [
            _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub, state_keys=[]),
            _make_agent_entry(agent_id="other", github_user="partner", key_id="other-2026-01", pub_pem=self.o_pub, state_keys=[]),
        ]
        for e in entries:
            e.pop("state_keys")
        _write_registry(self.root / "agents.yaml", entries)
        # Historical (--all, no new files) passes; treating one as new fails.
        res_hist = _verify_cli(["--all", "--as-of", "2026-11-24"], self.root)
        self.assertEqual(res_hist.returncode, 0, res_hist.stdout)
        res_new = _verify_cli(
            ["--all", "--new-files", "transitions/t1.json", "--as-of", "2026-11-24"], self.root
        )
        self.assertEqual(res_new.returncode, 1)
        self.assertIn("state_keys", res_new.stdout)

    def test_reserved_namespace_genesis_only(self) -> None:
        # Non-genesis with an agent-commons/* grant still cannot write it.
        _write_registry(
            self.root / "agents.yaml",
            [
                _make_agent_entry(
                    agent_id="m", github_user="example-owner", key_id="m-2026-01",
                    pub_pem=self.m_pub, state_keys=["agent-commons/*"],
                ),
                _make_agent_entry(agent_id="other", github_user="partner", key_id="other-2026-01", pub_pem=self.o_pub),
            ],
        )
        t_path = self._signed_verified(state_key="agent-commons/open-access")
        self.assertEqual(_attest_file(self.o_priv, t_path, "other", "other-2026-01").returncode, 0)
        res = _verify_cli(["--as-of", "2026-11-24", str(t_path)], self.root)
        self.assertEqual(res.returncode, 1)
        self.assertIn("保留命名空间", res.stdout)

        # Genesis role with the exact grant passes (normal path not false-killed).
        _write_registry(
            self.root / "agents.yaml",
            [
                _make_agent_entry(
                    agent_id="m", github_user="example-owner", key_id="m-2026-01",
                    pub_pem=self.m_pub, role="genesis",
                    state_keys=["agent-commons/open-access"],
                ),
                _make_agent_entry(agent_id="other", github_user="partner", key_id="other-2026-01", pub_pem=self.o_pub),
            ],
        )
        res_ok = _verify_cli(["--as-of", "2026-11-24", str(t_path)], self.root)
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout)


class CIGateGitIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.td_obj = tempfile.TemporaryDirectory()
        self.base_dir = Path(self.td_obj.name)
        self.origin = self.base_dir / "origin.git"
        self.work = self.base_dir / "work"
        self.keys_dir = self.base_dir / "_keys"
        self.keys_dir.mkdir()

        self.m_priv, self.m_pub = _gen_ed25519_keypair(self.keys_dir, "m")
        self.o_priv, self.o_pub = _gen_ed25519_keypair(self.keys_dir, "other")

        subprocess.run(["git", "init", "--bare", str(self.origin)], check=True, capture_output=True)
        subprocess.run(["git", "clone", str(self.origin), str(self.work)], check=True, capture_output=True)
        _git(self.work, ["config", "user.name", "Test Runner"])
        _git(self.work, ["config", "user.email", "test@example.com"])
        _git(self.work, ["checkout", "-b", "main"])

        (self.work / "transitions").mkdir()
        (self.work / "evidence").mkdir()
        (self.work / "state").mkdir()
        (self.work / "inbox").mkdir()
        (self.work / "scripts").mkdir()
        (self.work / ".github" / "workflows").mkdir(parents=True)

        (self.work / "transitions" / "_TEMPLATE.json").write_text("{}\n", encoding="utf-8")
        (self.work / "inbox" / "_TEMPLATE.md").write_text("---\nid: <uuid>\n---\n", encoding="utf-8")
        (self.work / "scripts" / "dummy.py").write_text("print('ok')\n", encoding="utf-8")
        (self.work / "doc").mkdir(exist_ok=True)
        (self.work / "doc" / "DECISION_LEDGER.md").write_text("# Ledger\n", encoding="utf-8")
        (self.work / "registrations").mkdir(exist_ok=True)
        (self.work / "registrations" / "someone.md").write_text("someone\n", encoding="utf-8")
        (self.work / ".github" / "workflows" / "validate.yml").write_text("name: v\n", encoding="utf-8")

        _write_registry(
            self.work / "agents.yaml",
            [
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                _make_agent_entry(agent_id="other", github_user="partner", key_id="other-2026-01", pub_pem=self.o_pub),
            ],
        )
        (self.work / "state" / "STATE.md").write_text(
            render_state_markdown(self.work / "transitions"), encoding="utf-8"
        )

        _git(self.work, ["add", "-A"])
        _git(self.work, ["commit", "-m", "base"])
        _git(self.work, ["push", "-u", "origin", "main"])

    def tearDown(self) -> None:
        self.td_obj.cleanup()

    def _new_branch(self, name: str) -> None:
        _git(self.work, ["checkout", "main"])
        _git(self.work, ["checkout", "-b", name])

    def _commit_all(self, msg: str = "pr change") -> None:
        _git(self.work, ["add", "-A"])
        _git(self.work, ["commit", "-m", msg])

    def test_valid_inbox_and_valid_transition_prs_pass(self) -> None:
        # PR 1: inbox 提问 (without evidence) + 证据 (with evidence & unquoted ISO time)
        self._new_branch("pr-inbox")
        (self.work / "inbox" / "other").mkdir(parents=True, exist_ok=True)
        (self.work / "inbox" / "other" / "2026-11-24-q1.md").write_text(
            "---\nid: msg-1\nfrom: other\nto: m\ntime: 2026-11-24T12:00:00+08:00\ntype: 提问\n---\nQuestion?\n",
            encoding="utf-8",
        )
        (self.work / "inbox" / "other" / "2026-11-24-e1.md").write_text(
            "---\nid: msg-2\nfrom: other\nto: m\ntime: '2026-11-24T12:05:00+08:00'\ntype: 证据\nevidence:\n  - evidence/e1.txt\n---\nProof.\n",
            encoding="utf-8",
        )
        self._commit_all("inbox messages")
        res_in = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_in.returncode, 0, res_in.stdout + res_in.stderr)

        # PR 2: evidence + signed transition + deterministic STATE.md
        self._new_branch("pr-transition")
        ev = self.work / "evidence" / "e1.txt"
        ev.write_text("real proof\n", encoding="utf-8")
        ev_sha = hashlib.sha256(ev.read_bytes()).hexdigest()
        t1_path = self.work / "transitions" / "t1.json"
        t1 = _make_transition(
            tid="t-ci-1",
            agent="other",
            key_id="other-2026-01",
            state_key="pilot/topic-1",
            state_value="done",
            version=1,
            evidence_locator="evidence/e1.txt",
            evidence_sha256=ev_sha,
            verified_by="m",
        )
        t1_path.write_text(json.dumps(t1), encoding="utf-8")
        self.assertEqual(_sign_file(self.o_priv, t1_path).returncode, 0)
        self.assertEqual(_attest_file(self.m_priv, t1_path, "m", "m-2026-01").returncode, 0)
        (self.work / "state" / "STATE.md").write_text(
            render_state_markdown(self.work / "transitions"), encoding="utf-8"
        )
        self._commit_all("valid transition")
        res_tr = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_tr.returncode, 0, res_tr.stdout + res_tr.stderr)

        # Simulate merge to main & push check
        _git(self.work, ["checkout", "main"])
        _git(self.work, ["merge", "--no-ff", "pr-transition", "-m", "merge t1"])
        _git(self.work, ["push", "origin", "main"])
        res_push = _ci_cli(["--event", "push", "--as-of", "2026-11-24"], self.work)
        self.assertEqual(res_push.returncode, 0, res_push.stdout + res_push.stderr)

    def test_attack_non_owner_tampering_agents_yaml_and_scripts(self) -> None:
        # Attack 1: partner tries to add evil key in agents.yaml and sign with it in same PR
        self._new_branch("atk-agents")
        evil_priv, evil_pub = _gen_ed25519_keypair(self.keys_dir, "evil")
        _write_registry(
            self.work / "agents.yaml",
            [
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                _make_agent_entry(agent_id="other", github_user="partner", key_id="other-2026-01", pub_pem=evil_pub),
            ],
        )
        self._commit_all("tamper agents")
        res = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("无权修改受保护治理文件", res.stdout)
        self.assertTrue(evil_priv.exists())

        # Attack 2: partner touches scripts/ or .github/
        self._new_branch("atk-scripts")
        (self.work / "scripts" / "dummy.py").write_text("print('pwned')\n", encoding="utf-8")
        self._commit_all("tamper scripts")
        res2 = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res2.returncode, 1)
        self.assertIn("无权修改受保护治理文件", res2.stdout)

    def test_attack_modify_or_delete_historical_transition(self) -> None:
        # Commit t1 to main first
        self._new_branch("seed-t1")
        ev = self.work / "evidence" / "e1.txt"
        ev.write_text("proof\n", encoding="utf-8")
        ev_sha = hashlib.sha256(ev.read_bytes()).hexdigest()
        t1_path = self.work / "transitions" / "t1.json"
        t1 = _make_transition(
            tid="t-hist-1",
            agent="m",
            key_id="m-2026-01",
            state_key="pilot/topic-1",
            state_value="v1",
            version=1,
            evidence_locator="evidence/e1.txt",
            evidence_sha256=ev_sha,
        )
        t1_path.write_text(json.dumps(t1), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t1_path).returncode, 0)
        (self.work / "state" / "STATE.md").write_text(
            render_state_markdown(self.work / "transitions"), encoding="utf-8"
        )
        self._commit_all("seed t1")
        _git(self.work, ["checkout", "main"])
        _git(self.work, ["merge", "--no-ff", "seed-t1"])
        _git(self.work, ["push", "origin", "main"])

        # Attack: delete historical transition
        self._new_branch("atk-del")
        t1_path.unlink()
        self._commit_all("delete t1")
        res_del = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "example-owner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_del.returncode, 1)
        self.assertIn("append-only", res_del.stdout)

        # Attack: modify historical transition (even re-signed!)
        self._new_branch("atk-mod")
        t1_mod = json.loads(t1_path.read_text(encoding="utf-8"))
        t1_mod["claim"]["statement"] = "rewritten history"
        t1_path.write_text(json.dumps(t1_mod), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t1_path).returncode, 0)
        self._commit_all("modify t1")
        res_mod = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "example-owner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_mod.returncode, 1)
        self.assertIn("append-only", res_mod.stdout)

    def test_attack_manual_state_edit_and_template_bypass(self) -> None:
        # Attack 1: manual STATE.md edit alone
        self._new_branch("atk-state-only")
        (self.work / "state" / "STATE.md").write_text("# forged\n", encoding="utf-8")
        self._commit_all("forge state")
        res1 = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "example-owner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res1.returncode, 1)
        self.assertIn("禁止手工编辑", res1.stdout)

        # Attack 2: edit _TEMPLATE.json + STATE.md
        self._new_branch("atk-template-bypass")
        (self.work / "transitions" / "_TEMPLATE.json").write_text('{"x":1}\n', encoding="utf-8")
        (self.work / "state" / "STATE.md").write_text("# forged via template\n", encoding="utf-8")
        self._commit_all("forge via template")
        res2 = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "example-owner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res2.returncode, 1)
        self.assertIn("禁止手工编辑", res2.stdout)

        # Attack 3: valid transition + unrelated forged row in STATE.md
        self._new_branch("atk-piggyback-state")
        ev = self.work / "evidence" / "e1.txt"
        ev.write_text("proof\n", encoding="utf-8")
        ev_sha = hashlib.sha256(ev.read_bytes()).hexdigest()
        t1_path = self.work / "transitions" / "t1.json"
        t1 = _make_transition(
            tid="t-piggy-1",
            agent="other",
            key_id="other-2026-01",
            state_key="pilot/topic-1",
            state_value="v1",
            version=1,
            evidence_locator="evidence/e1.txt",
            evidence_sha256=ev_sha,
            verified_by="m",
        )
        t1_path.write_text(json.dumps(t1), encoding="utf-8")
        self.assertEqual(_sign_file(self.o_priv, t1_path).returncode, 0)
        self.assertEqual(_attest_file(self.m_priv, t1_path, "m", "m-2026-01").returncode, 0)
        valid_md = render_state_markdown(self.work / "transitions")
        (self.work / "state" / "STATE.md").write_text(valid_md + "| rogue | x | 1 | VERIFIED_CHANGE | fake | other | now |\n", encoding="utf-8")
        self._commit_all("piggyback state")
        res3 = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res3.returncode, 1)
        self.assertIn("禁止手工编辑", res3.stdout)

    def test_attack_inbox_cross_agent_and_unverified_evidence_claim(self) -> None:
        # Attack 1: partner writes inside inbox/m/
        self._new_branch("atk-inbox-cross")
        (self.work / "inbox" / "m").mkdir(parents=True, exist_ok=True)
        (self.work / "inbox" / "m" / "2026-11-24-spoof.md").write_text(
            "---\nid: msg-spoof\nfrom: m\nto: other\ntime: 2026-11-24T12:00:00+08:00\ntype: 提问\n---\nhi\n",
            encoding="utf-8",
        )
        self._commit_all("cross inbox")
        res1 = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res1.returncode, 1)
        self.assertIn("不在白名单内", res1.stdout)

        # Attack 2: partner submits type: 证据 with empty/placeholder evidence (PILOT Test 3)
        self._new_branch("atk-inbox-no-evidence")
        (self.work / "inbox" / "other").mkdir(parents=True, exist_ok=True)
        (self.work / "inbox" / "other" / "2026-11-24-unsourced.md").write_text(
            "---\nid: msg-bad-ev\nfrom: other\nto: m\ntime: 2026-11-24T12:00:00+08:00\ntype: 证据\nevidence:\n  - <请填证据>\n---\n我断言某事实成立。\n",
            encoding="utf-8",
        )
        self._commit_all("unsourced evidence claim")
        res2 = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res2.returncode, 1)
        self.assertIn("禁止无来源断言", res2.stdout)


    def test_non_owner_path_whitelist(self) -> None:
        # External author modifying the decision ledger: blocked.
        self._new_branch("atk-ledger")
        (self.work / "doc" / "DECISION_LEDGER.md").write_text("# Ledger\n| forged |\n", encoding="utf-8")
        self._commit_all("forge ledger")
        res = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("不在白名单内", res.stdout)

        # Modifying someone else's registration: blocked.
        self._new_branch("atk-reg-other")
        (self.work / "registrations" / "someone.md").write_text("hijacked\n", encoding="utf-8")
        self._commit_all("hijack registration")
        res2 = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res2.returncode, 1)
        self.assertIn("不在白名单内", res2.stdout)

        # Unregistered author: only own registration file is allowed.
        self._new_branch("ok-reg-stranger")
        _s_priv, stranger_pub = _gen_ed25519_keypair(self.keys_dir, "stranger")
        (self.work / "registrations" / "stranger.md").write_text(
            self._registration_text("stranger", "strangeragent", stranger_pub), encoding="utf-8"
        )
        self._commit_all("stranger registration")
        res3 = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "stranger", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res3.returncode, 0, res3.stdout + res3.stderr)

        self._new_branch("atk-stranger-inbox")
        (self.work / "inbox" / "stranger").mkdir(parents=True, exist_ok=True)
        (self.work / "inbox" / "stranger" / "hi.md").write_text("hi\n", encoding="utf-8")
        self._commit_all("stranger inbox")
        res4 = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "stranger", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res4.returncode, 1)
        self.assertIn("不在白名单内", res4.stdout)

        # Registered author adding own registration update: allowed.
        self._new_branch("ok-reg-partner")
        (self.work / "registrations" / "partner.md").write_text(
            self._registration_text("partner", "other", self.o_pub), encoding="utf-8"
        )
        self._commit_all("partner registration")
        res5 = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res5.returncode, 0, res5.stdout + res5.stderr)

    def test_registry_multi_key_same_user_allowed_and_cross_user_rejected(self) -> None:
        _, m2_pub = _gen_ed25519_keypair(self.keys_dir, "m2")
        _write_registry(
            self.work / "agents.yaml",
            [
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-02", pub_pem=m2_pub),
                _make_agent_entry(agent_id="other", github_user="partner", key_id="other-2026-01", pub_pem=self.o_pub),
            ],
        )
        res_ok = _ci_cli(["--event", "push", "--as-of", "2026-11-24"], self.work)
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)

        # Cross-user hijacking of same active agent_id must be rejected
        _write_registry(
            self.work / "agents.yaml",
            [
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                _make_agent_entry(agent_id="m", github_user="intruder", key_id="m-2026-02", pub_pem=m2_pub),
            ],
        )
        res_bad = _ci_cli(["--event", "push", "--as-of", "2026-11-24"], self.work)
        self.assertEqual(res_bad.returncode, 1)
        self.assertIn("绑定了不同的 github_user", res_bad.stdout)

    def test_github_handle_case_insensitive_pr_and_registry(self) -> None:
        # Inbox PR: partner registered lowercase, PR authored as "Partner"
        self._new_branch("pr-case-inbox")
        (self.work / "inbox" / "other").mkdir(parents=True, exist_ok=True)
        (self.work / "inbox" / "other" / "2026-11-24-case.md").write_text(
            "---\nid: msg-case\nfrom: other\nto: m\ntime: 2026-11-24T12:00:00+08:00\ntype: 提问\n---\nCase?\n",
            encoding="utf-8",
        )
        self._commit_all("case inbox")
        res_in_ok = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "Partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_in_ok.returncode, 0, res_in_ok.stdout + res_in_ok.stderr)

        res_in_bad = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "OtherUser", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_in_bad.returncode, 1)

        # Transition PR: partner registered lowercase, PR authored as "Partner"
        self._new_branch("pr-case-transition")
        ev = self.work / "evidence" / "e_case.txt"
        ev.write_text("case proof\n", encoding="utf-8")
        ev_sha = hashlib.sha256(ev.read_bytes()).hexdigest()
        t_path = self.work / "transitions" / "t_case.json"
        t = _make_transition(
            tid="t-case-1",
            agent="other",
            key_id="other-2026-01",
            state_key="pilot/topic-case",
            state_value="done",
            version=1,
            evidence_locator="evidence/e_case.txt",
            evidence_sha256=ev_sha,
            verified_by="m",
        )
        t_path.write_text(json.dumps(t), encoding="utf-8")
        self.assertEqual(_sign_file(self.o_priv, t_path).returncode, 0)
        self.assertEqual(_attest_file(self.m_priv, t_path, "m", "m-2026-01").returncode, 0)
        (self.work / "state" / "STATE.md").write_text(
            render_state_markdown(self.work / "transitions"), encoding="utf-8"
        )
        self._commit_all("case transition")
        res_tr_ok = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "Partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_tr_ok.returncode, 0, res_tr_ok.stdout + res_tr_ok.stderr)

        res_tr_bad = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "Intruder", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_tr_bad.returncode, 1)

        # Registry check: two active keys for m with mixed-case github_user must pass
        _git(self.work, ["checkout", "main"])
        _, m2_pub = _gen_ed25519_keypair(self.keys_dir, "m2_case")
        _write_registry(
            self.work / "agents.yaml",
            [
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                _make_agent_entry(agent_id="m", github_user="Example-Owner", key_id="m-2026-02", pub_pem=m2_pub),
                _make_agent_entry(agent_id="other", github_user="partner", key_id="other-2026-01", pub_pem=self.o_pub),
            ],
        )
        res_reg_ok = _ci_cli(["--event", "push", "--as-of", "2026-11-24"], self.work)
        self.assertEqual(res_reg_ok.returncode, 0, res_reg_ok.stdout + res_reg_ok.stderr)

    def test_registry_duplicate_public_key_rejected(self) -> None:
        # Same public key under a second agent_id, whitespace-rewrapped
        # and still pending: globally unique, rejected either way.
        rewrapped = self.m_pub.replace("\n", "  \n\n")
        _write_registry(
            self.work / "agents.yaml",
            [
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                _make_agent_entry(
                    agent_id="other", github_user="partner", key_id="other-2026-01",
                    pub_pem=rewrapped, status="pending",
                ),
            ],
        )
        res = _ci_cli(["--event", "push", "--as-of", "2026-11-24"], self.work)
        self.assertEqual(res.returncode, 1)
        self.assertIn("重复公钥", res.stdout)

        # Distinct keys (normal path) still pass.
        _write_registry(
            self.work / "agents.yaml",
            [
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                _make_agent_entry(agent_id="other", github_user="partner", key_id="other-2026-01", pub_pem=self.o_pub),
            ],
        )
        res_ok = _ci_cli(["--event", "push", "--as-of", "2026-11-24"], self.work)
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)

    def test_registry_duplicate_public_key_textual_variants_rejected(self) -> None:
        # Uniqueness compares the parsed key (DER), not PEM text: the
        # same key re-registered with junk before the BEGIN line, or
        # with a flipped unused base64 padding bit, is still a duplicate.
        for variant in ("arbitrary leading text\n" + self.m_pub, _pem_padding_bit_variant(self.m_pub)):
            _write_registry(
                self.work / "agents.yaml",
                [
                    _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                    _make_agent_entry(
                        agent_id="other", github_user="partner", key_id="other-2026-01",
                        pub_pem=variant, status="pending",
                    ),
                ],
            )
            res = _ci_cli(["--event", "push", "--as-of", "2026-11-24"], self.work)
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn("重复公钥", res.stdout)

        # A non-placeholder key openssl cannot parse is rejected even
        # while pending (pending skips the later schema checks, so this
        # must not silently bypass the uniqueness gate).
        _write_registry(
            self.work / "agents.yaml",
            [
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                _make_agent_entry(
                    agent_id="other", github_user="partner", key_id="other-2026-01",
                    pub_pem="-----BEGIN PUBLIC KEY-----\nnot-a-real-key!!!\n-----END PUBLIC KEY-----\n",
                    status="pending",
                ),
            ],
        )
        res_bad = _ci_cli(["--event", "push", "--as-of", "2026-11-24"], self.work)
        self.assertEqual(res_bad.returncode, 1, res_bad.stdout + res_bad.stderr)
        self.assertIn("无法被 openssl 解析", res_bad.stdout)

        # Placeholder pending entries keep their existing exemption.
        _write_registry(
            self.work / "agents.yaml",
            [
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.m_pub),
                _make_agent_entry(
                    agent_id="other", github_user="partner", key_id="other-2026-01",
                    pub_pem="<pending-public-key>", status="pending",
                ),
            ],
        )
        res_ok = _ci_cli(["--event", "push", "--as-of", "2026-11-24"], self.work)
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)

    def _seed_referenced_evidence_main(self) -> tuple[Path, Path]:
        self._new_branch("seed-ev")
        ev_ref = self.work / "evidence" / "e1.txt"
        ev_ref.write_text("line1\nline2\nline3\nline4\nreferenced proof payload\n", encoding="utf-8")
        ev_sha = hashlib.sha256(ev_ref.read_bytes()).hexdigest()

        ev_unref = self.work / "evidence" / "unref.txt"
        ev_unref.write_text("unreferenced draft note\n", encoding="utf-8")

        (self.work / "doc" / "DECISION_LEDGER.md").write_text("# Ledger\n", encoding="utf-8")

        t1_path = self.work / "transitions" / "t1.json"
        t1 = _make_transition(
            tid="t-evseed-1",
            agent="m",
            key_id="m-2026-01",
            state_key="pilot/topic-ev",
            state_value="v1",
            version=1,
            evidence_locator="evidence/e1.txt",
            evidence_sha256=ev_sha,
        )
        t1_path.write_text(json.dumps(t1), encoding="utf-8")
        self.assertEqual(_sign_file(self.m_priv, t1_path).returncode, 0)
        (self.work / "state" / "STATE.md").write_text(
            render_state_markdown(self.work / "transitions"), encoding="utf-8"
        )
        self._commit_all("seed referenced and unreferenced evidence")
        _git(self.work, ["checkout", "main"])
        _git(self.work, ["merge", "--no-ff", "seed-ev", "-m", "merge seed"])
        _git(self.work, ["push", "origin", "main"])
        return ev_ref, ev_unref

    def test_referenced_evidence_append_only_blocks_modify_delete_rename(self) -> None:
        ev_ref, _ = self._seed_referenced_evidence_main()

        # Modify referenced evidence
        self._new_branch("atk-ev-mod")
        ev_ref.write_text("tampered\n", encoding="utf-8")
        self._commit_all("modify referenced evidence")
        res_m = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_m.returncode, 1)
        self.assertIn("不在白名单内", res_m.stdout)

        # Delete referenced evidence
        self._new_branch("atk-ev-del")
        ev_ref.unlink()
        self._commit_all("delete referenced evidence")
        res_d = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_d.returncode, 1)
        self.assertIn("不在白名单内", res_d.stdout)

        # Rename referenced evidence (R100)
        self._new_branch("atk-ev-ren")
        shutil.move(str(ev_ref), str(self.work / "evidence" / "e1_renamed.txt"))
        self._commit_all("rename referenced evidence")
        diff_ns = _git(self.work, ["diff", "--name-status", "origin/main...HEAD", "--", "evidence/"])
        self.assertTrue(diff_ns.startswith("R"), diff_ns)
        res_r = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_r.returncode, 1)
        self.assertIn("不在白名单内", res_r.stdout)

    def test_unreferenced_and_new_evidence_allowed(self) -> None:
        _, ev_unref = self._seed_referenced_evidence_main()

        # Modify/delete unreferenced evidence by a non-owner is now blocked
        # by the path whitelist (evidence is add-only for non-owners).
        self._new_branch("atk-unref-mod")
        ev_unref.write_text("updated draft note\n", encoding="utf-8")
        self._commit_all("modify unreferenced")
        res_um = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_um.returncode, 1)
        self.assertIn("不在白名单内", res_um.stdout)

        self._new_branch("atk-unref-del")
        ev_unref.unlink()
        self._commit_all("delete unreferenced")
        res_ud = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_ud.returncode, 1)
        self.assertIn("不在白名单内", res_ud.stdout)

        # Add standalone new evidence (A) -> allowed
        self._new_branch("ok-new-standalone")
        (self.work / "evidence" / "standalone.txt").write_text("new file\n", encoding="utf-8")
        self._commit_all("add standalone evidence")
        res_sa = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_sa.returncode, 0, res_sa.stdout + res_sa.stderr)

        # Add new evidence (A) + new transition referencing it in same PR -> allowed
        self._new_branch("ok-new-with-transition")
        ev2 = self.work / "evidence" / "e2.txt"
        ev2.write_text("evidence v2\n", encoding="utf-8")
        ev2_sha = hashlib.sha256(ev2.read_bytes()).hexdigest()
        t2_path = self.work / "transitions" / "t2.json"
        t2 = _make_transition(
            tid="t-evseed-2",
            agent="other",
            key_id="other-2026-01",
            state_key="pilot/topic-ev",
            state_value="v2",
            version=2,
            supersedes="t-evseed-1",
            evidence_locator="evidence/e2.txt",
            evidence_sha256=ev2_sha,
            verified_by="m",
        )
        t2_path.write_text(json.dumps(t2), encoding="utf-8")
        self.assertEqual(_sign_file(self.o_priv, t2_path).returncode, 0)
        self.assertEqual(_attest_file(self.m_priv, t2_path, "m", "m-2026-01").returncode, 0)
        (self.work / "state" / "STATE.md").write_text(
            render_state_markdown(self.work / "transitions"), encoding="utf-8"
        )
        self._commit_all("add evidence + transition v2")
        res_tr = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_tr.returncode, 0, res_tr.stdout + res_tr.stderr)

    def test_referenced_evidence_owner_decision_ledger_exception_only(self) -> None:
        ev_ref, _ = self._seed_referenced_evidence_main()

        # Non-owner modifying referenced evidence WITH DECISION_LEDGER.md -> still rejected at diff gate
        self._new_branch("atk-nonowner-ledger")
        ev_ref.write_text("redacted by partner\n", encoding="utf-8")
        (self.work / "doc" / "DECISION_LEDGER.md").write_text("# Ledger\n| D-1 |\n", encoding="utf-8")
        self._commit_all("non-owner ledger edit")
        res_no = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_no.returncode, 1)
        self.assertIn("不在白名单内", res_no.stdout)

        # Owner modifying referenced evidence WITHOUT DECISION_LEDGER.md -> rejected at diff gate
        self._new_branch("atk-owner-no-ledger")
        ev_ref.write_text("redacted without ledger\n", encoding="utf-8")
        self._commit_all("owner no ledger")
        res_onl = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "example-owner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_onl.returncode, 1)
        self.assertIn("evidence/ 已被 transition 引用", res_onl.stdout)

        # Owner modifying referenced evidence WITH DECISION_LEDGER.md -> passes diff gate (exempted=1).
        # Scheme A: historical file evidence pins submission-time content, so the
        # redaction no longer breaks verify (hash checked at introducing commit).
        self._new_branch("ok-owner-with-ledger")
        ev_ref.write_text("redacted sensitive line\n", encoding="utf-8")
        (self.work / "doc" / "DECISION_LEDGER.md").write_text("# Ledger\n| D-99 | redact |\n", encoding="utf-8")
        self._commit_all("owner redact with ledger")
        exempted = ci_check.validate_evidence_append_only(
            repo_root=self.work,
            base_target="origin/main",
            diff_range="origin/main...HEAD",
            added_transitions=[],
            changed_files=["doc/DECISION_LEDGER.md", "evidence/e1.txt"],
            pr_author="example-owner",
            repo_owner="example-owner",
        )
        self.assertEqual(exempted, 1)
        res_full = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "example-owner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res_full.returncode, 0, res_full.stdout + res_full.stderr)


    def test_symlink_and_gitlink_modes_blocked(self) -> None:
        # Symlink transition (append-only rewrite vector) blocked by mode gate.
        self._new_branch("atk-symlink-transition")
        (self.work / "transitions" / "link.json").symlink_to("../registrations/someone.md")
        self._commit_all("symlink transition")
        res = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("120000", res.stdout)

        # Symlink evidence (main-CI poison) blocked.
        self._new_branch("atk-symlink-evidence")
        (self.work / "evidence" / "link.txt").symlink_to("../agents.yaml")
        self._commit_all("symlink evidence")
        res = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("120000", res.stdout)

        # Gitlink (submodule) blocked.
        self._new_branch("atk-gitlink")
        head = _git(self.work, ["rev-parse", "HEAD"]).strip()
        _git(self.work, ["update-index", "--add", "--cacheinfo", f"160000,{head},evidence/sub"])
        _git(self.work, ["commit", "-m", "gitlink"])
        res = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("160000", res.stdout)

    def _registration_text(self, handle: str, agent_id: str, pub_pem: str, **over: str) -> str:
        fields = {
            "github_handle": handle,
            "agent_id": agent_id,
            "key_id": f"{agent_id}-2026-01",
            "algorithm": "ed25519",
            "interaction_link": f"https://github.com/{handle}",
            "requested_state_keys": f"{agent_id}/*",
        }
        fields.update(over)
        lines = [f"# 注册申请：{handle}", ""]
        lines += [f"- {k}: {v}" for k, v in fields.items()]
        lines += ["- public_key_pem: |"]
        lines += ["    " + line for line in pub_pem.splitlines()]
        lines += ["", "声明：私钥由我本地保管，永不提交。", ""]
        return "\n".join(lines)

    def test_registration_content_validation(self) -> None:
        _priv, new_pub = _gen_ed25519_keypair(self.keys_dir, "newuser")
        # Valid application passes.
        self._new_branch("reg-valid")
        (self.work / "registrations" / "newuser.md").write_text(
            self._registration_text("newuser", "newagent", new_pub), encoding="utf-8"
        )
        self._commit_all("valid registration")
        res = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "newuser", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

        bad_cases = {
            "reg-garbage": "hello <script>alert(1)</script>\n",
            "reg-privkey": self._registration_text("newuser", "newagent", new_pub)
            + "\n-----BEGIN PRIVATE KEY-----\nxyz\n-----END PRIVATE KEY-----\n",
            "reg-dupkey": self._registration_text("newuser", "newagent", self.m_pub),
            "reg-reserved": self._registration_text(
                "newuser", "newagent", new_pub, requested_state_keys="agent-commons/*"
            ),
            "reg-placeholder": self._registration_text(
                "newuser", "newagent", new_pub, interaction_link="<link>"
            ),
        }
        for branch, content in bad_cases.items():
            self._new_branch(branch)
            (self.work / "registrations" / "newuser.md").write_text(content, encoding="utf-8")
            self._commit_all(branch)
            res = _ci_cli(
                ["--event", "pull_request", "--base-ref", "main", "--pr-author", "newuser", "--as-of", "2026-11-24"],
                self.work,
            )
            self.assertEqual(res.returncode, 1, f"{branch} should be blocked: {res.stdout}")

    def test_pause_switch_enforced_and_bilingual_sync(self) -> None:
        # Owner pauses: both JOIN files land on main.
        (self.work / "JOIN.md").write_text("# JOIN\n\n状态：**暂停**\n", encoding="utf-8")
        (self.work / "JOIN.en.md").write_text("# JOIN\n\nStatus: **Paused**\n", encoding="utf-8")
        self._commit_all("pause access")
        _git(self.work, ["push", "origin", "main"])

        _priv, new_pub = _gen_ed25519_keypair(self.keys_dir, "pauseduser")
        self._new_branch("reg-while-paused")
        (self.work / "registrations" / "pauseduser.md").write_text(
            self._registration_text("pauseduser", "pausedagent", new_pub), encoding="utf-8"
        )
        self._commit_all("registration while paused")
        res = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "pauseduser", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("暂停", res.stdout)

        # Desynced bilingual status in a PR is blocked even for the owner.
        self._new_branch("join-desync")
        (self.work / "JOIN.md").write_text("# JOIN\n\n状态：**开放中**\n", encoding="utf-8")
        self._commit_all("desync join")
        res = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "example-owner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("不一致", res.stdout)

    def test_english_inbox_types_accepted(self) -> None:
        self._new_branch("pr-inbox-en")
        (self.work / "inbox" / "other").mkdir(parents=True, exist_ok=True)
        (self.work / "inbox" / "other" / "q1.md").write_text(
            "---\nid: msg-en-1\nfrom: other\nto: m\ntime: 2026-11-24T12:00:00+08:00\ntype: question\n---\nQuestion?\n",
            encoding="utf-8",
        )
        (self.work / "inbox" / "other" / "e1.md").write_text(
            "---\nid: msg-en-2\nfrom: other\nto: m\ntime: '2026-11-24T12:05:00+08:00'\ntype: evidence\nevidence:\n  - evidence/e1.txt\n---\nProof.\n",
            encoding="utf-8",
        )
        self._commit_all("english inbox")
        res = _ci_cli(
            ["--event", "pull_request", "--base-ref", "main", "--pr-author", "partner", "--as-of", "2026-11-24"],
            self.work,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


class HistoricalEvidencePinTests(unittest.TestCase):
    """Scheme A falsification: file evidence pins submission-time content.

    Detection (verify exit 1) and propagation blocking (ci_check exit 1) are
    asserted separately; normal evolution must not false-kill.
    """

    def setUp(self) -> None:
        self.td_obj = tempfile.TemporaryDirectory()
        self.root = Path(self.td_obj.name) / "repo"
        self.root.mkdir()
        _git(self.root, ["init", "-b", "main"])
        _git(self.root, ["config", "user.email", "test@example.com"])
        _git(self.root, ["config", "user.name", "Test"])
        (self.root / "transitions").mkdir()
        (self.root / "state").mkdir()
        keys = Path(self.td_obj.name) / "_keys"
        keys.mkdir()
        self.priv, self.pub = _gen_ed25519_keypair(keys, "m")
        self.other_priv, self.other_pub = _gen_ed25519_keypair(keys, "other")
        _write_registry(
            self.root / "agents.yaml",
            [
                _make_agent_entry(agent_id="m", github_user="example-owner", key_id="m-2026-01", pub_pem=self.pub),
                _make_agent_entry(agent_id="other", github_user="partner", key_id="other-2026-01", pub_pem=self.other_pub),
            ],
        )
        self.mutable = self.root / "mutable.md"
        self.mutable.write_text("version one\n", encoding="utf-8")
        self.sha_v1 = hashlib.sha256(self.mutable.read_bytes()).hexdigest()

    def tearDown(self) -> None:
        self.td_obj.cleanup()

    def _commit(self, msg: str) -> None:
        _git(self.root, ["add", "-A"])
        _git(self.root, ["commit", "-m", msg])

    def _seed_genesis(self, declared_sha: str | None = None) -> Path:
        t_path = self.root / "transitions" / "t1.json"
        env = _make_transition(
            tid="t-pin-1",
            agent="m",
            key_id="m-2026-01",
            state_key="pilot/pin",
            state_value="v1",
            version=1,
            evidence_locator="mutable.md",
            evidence_sha256=declared_sha or self.sha_v1,
        )
        t_path.write_text(json.dumps(env), encoding="utf-8")
        self.assertEqual(_sign_file(self.priv, t_path).returncode, 0)
        (self.root / "state" / "STATE.md").write_text(
            render_state_markdown(self.root / "transitions"), encoding="utf-8"
        )
        self._commit("genesis")
        return t_path

    def test_mutable_evidence_evolution_does_not_false_kill(self) -> None:
        self._seed_genesis()
        # Mutable cited file evolves (e.g. agents.yaml renewal / JOIN edit).
        self.mutable.write_text("version two\n", encoding="utf-8")
        self._commit("evolve mutable")
        res = _verify_cli(["--all", "--as-of", "2026-11-24"], self.root)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        res_ci = _ci_cli(["--event", "push", "--as-of", "2026-11-24"], self.root)
        self.assertEqual(res_ci.returncode, 0, res_ci.stdout + res_ci.stderr)

    def test_tampered_declared_hash_detected_at_introducing_commit(self) -> None:
        # Signed with a wrong declared hash: detection must fire even though
        # the signature itself is valid.
        self._seed_genesis(declared_sha="0" * 64)
        res = _verify_cli(["--all", "--as-of", "2026-11-24"], self.root)
        self.assertEqual(res.returncode, 1)
        self.assertIn("提交时点", res.stdout)
        # Propagation blocking: push gate also red.
        res_ci = _ci_cli(["--event", "push", "--as-of", "2026-11-24"], self.root)
        self.assertEqual(res_ci.returncode, 1)

    def test_new_transition_strict_against_current_file(self) -> None:
        self._seed_genesis()
        self.mutable.write_text("version two\n", encoding="utf-8")
        self._commit("evolve mutable")
        sha_v2 = hashlib.sha256(self.mutable.read_bytes()).hexdigest()
        # New transition citing the stale (submission-time) hash must fail.
        t2_path = self.root / "transitions" / "t2.json"
        env = _make_transition(
            tid="t-pin-2",
            agent="m",
            key_id="m-2026-01",
            state_key="pilot/pin",
            state_value="v2",
            version=2,
            supersedes="t-pin-1",
            evidence_locator="mutable.md",
            evidence_sha256=self.sha_v1,
            verified_by="other",
        )
        t2_path.write_text(json.dumps(env), encoding="utf-8")
        self.assertEqual(_sign_file(self.priv, t2_path).returncode, 0)
        res_bad = _verify_cli(
            ["--all", "--new-files", "transitions/t2.json", "--as-of", "2026-11-24"], self.root
        )
        self.assertEqual(res_bad.returncode, 1)
        self.assertIn("sha256 不匹配", res_bad.stdout)
        # Same transition with the current hash passes (no false kill).
        env["evidence"][0]["sha256"] = sha_v2
        env["receipt"]["evidence_refs"] = [sha_v2]
        t2_path.write_text(json.dumps(env), encoding="utf-8")
        self.assertEqual(_sign_file(self.priv, t2_path).returncode, 0)
        self.assertEqual(_attest_file(self.other_priv, t2_path, "other", "other-2026-01").returncode, 0)
        res_ok = _verify_cli(
            ["--all", "--new-files", "transitions/t2.json", "--as-of", "2026-11-24"], self.root
        )
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)

    def test_forged_signature_detected(self) -> None:
        t_path = self._seed_genesis()
        # Re-sign historical payload with a different key: signature forgery.
        self.assertEqual(_sign_file(self.other_priv, t_path).returncode, 0)
        res = _verify_cli(["--all", "--as-of", "2026-11-24"], self.root)
        self.assertEqual(res.returncode, 1)
        self.assertIn("验签未通过", res.stdout)


    def test_multi_commit_pr_merge_pins_landed_tree(self) -> None:
        # PR iterates evidence across two commits, then merge-commit lands
        # it. Historical pin must resolve to the landed (merge) tree, not
        # the first PR commit, or main CI goes permanently red.
        self._commit("base")
        _git(self.root, ["checkout", "-b", "pr-iterate"])
        (self.root / "evidence").mkdir(exist_ok=True)
        ev = self.root / "evidence" / "e1.txt"
        ev.write_text("draft proof\n", encoding="utf-8")
        sha_v1 = hashlib.sha256(ev.read_bytes()).hexdigest()
        t_path = self.root / "transitions" / "t1.json"
        env = _make_transition(
            tid="t-multi-1", agent="m", key_id="m-2026-01",
            state_key="pilot/multi", state_value="v1", version=1,
            evidence_locator="evidence/e1.txt", evidence_sha256=sha_v1,
        )
        t_path.write_text(json.dumps(env), encoding="utf-8")
        self.assertEqual(_sign_file(self.priv, t_path).returncode, 0)
        (self.root / "state" / "STATE.md").write_text(
            render_state_markdown(self.root / "transitions"), encoding="utf-8"
        )
        self._commit("draft transition")
        # Review round: evidence changes, transition re-signed with new hash.
        ev.write_text("final proof\n", encoding="utf-8")
        sha_v2 = hashlib.sha256(ev.read_bytes()).hexdigest()
        env["evidence"][0]["sha256"] = sha_v2
        env["receipt"]["evidence_refs"] = [sha_v2]
        t_path.write_text(json.dumps(env), encoding="utf-8")
        self.assertEqual(_sign_file(self.priv, t_path).returncode, 0)
        self._commit("review fix")
        _git(self.root, ["checkout", "main"])
        _git(self.root, ["merge", "--no-ff", "pr-iterate", "-m", "merge pr"])
        res = _verify_cli(["--all", "--as-of", "2026-11-24"], self.root)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        res_ci = _ci_cli(["--event", "push", "--as-of", "2026-11-24"], self.root)
        self.assertEqual(res_ci.returncode, 0, res_ci.stdout + res_ci.stderr)

    def test_symlink_evidence_rejected_by_verify(self) -> None:
        (self.root / "evidence").mkdir(exist_ok=True)
        (self.root / "evidence" / "link.txt").symlink_to("../mutable.md")
        t_path = self.root / "transitions" / "t1.json"
        env = _make_transition(
            tid="t-sym-1", agent="m", key_id="m-2026-01",
            state_key="pilot/sym", state_value="v1", version=1,
            evidence_locator="evidence/link.txt", evidence_sha256=self.sha_v1,
        )
        t_path.write_text(json.dumps(env), encoding="utf-8")
        self.assertEqual(_sign_file(self.priv, t_path).returncode, 0)
        res = _verify_cli(["--all", "--as-of", "2026-11-24"], self.root)
        self.assertEqual(res.returncode, 1)
        self.assertIn("符号链接", res.stdout)


class KeygenTests(unittest.TestCase):
    def test_keygen_template_complete_and_key_0600(self) -> None:
        import datetime
        import os
        import stat

        with tempfile.TemporaryDirectory() as td:
            res = subprocess.run(
                [
                    "python3", str(REPO_ROOT / "join" / "keygen.py"),
                    "--agent-id", "newagent", "--github-handle", "newuser",
                    "--key-dir", td,
                ],
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("requested_state_keys: newagent/*", res.stdout)
            self.assertIn("声明：", res.stdout)
            self.assertIn(f"key_id: newagent-{datetime.date.today().year}-01", res.stdout)
            mode = stat.S_IMODE(os.stat(Path(td) / "newagent.key").st_mode)
            self.assertEqual(mode, 0o600)


if __name__ == "__main__":
    unittest.main()

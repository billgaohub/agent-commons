#!/usr/bin/env python3
"""对一条 transition 签名 / counter-sign attestation（ed25519，v0.1 envelope）。

签名者模式（默认）：
    python3 scripts/sign.py --key <私钥 PEM> --in transitions/<file>.json
    签名覆盖 canonical bytes：除 `signature.value` 与 `attestation` 外的全
    envelope。VERIFIED_* 的 verified_by 必须预先填独立验证者的 agent_id，
    签名后再交验证者 counter-sign。重新签名会移除旧 attestation（digest 已变）。

验证者模式（attestation）：
    python3 scripts/sign.py --attest --agent-id <验证者 agent_id> \
        --key-id <验证者 key_id> --key <验证者私钥 PEM> \
        --in transitions/<file>.json
    仅对已由签名者签名的 VERIFIED_* transition 有效；写入 attestation：
    绑定 transition_id + verdict + transition_digest（sha256，canonical
    envelope 排除 attestation、含 signature.value），counter-signature 覆盖
    canonical attestation payload（排除 attestation.signature.value）。
    attester 必须是 agents.yaml 中 active、未过期、异于签名者的已登记身份，
    且 verification/receipt 的 verified_by 已等于 attester agent_id。

共同约定：RFC 8785 UTF-16-BE key 顺序、无多余空白、禁止浮点数；签名值用
无填充 base64url。私钥永不进仓。
依赖：openssl 命令行（Ed25519 走 `openssl pkeyutl -rawin`）。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from canonical import (  # noqa: E402
    attestation_payload_bytes,
    b64url_encode,
    canonical_bytes,
    transition_digest,
)


def _openssl_sign(key_path: str, data: bytes) -> bytes:
    with tempfile.TemporaryDirectory() as td:
        data_file = Path(td) / "canonical.json"
        sig_file = Path(td) / "sig.bin"
        data_file.write_bytes(data)
        r = subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-inkey",
                key_path,
                "-rawin",
                "-in",
                str(data_file),
                "-out",
                str(sig_file),
            ],
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            raise RuntimeError(f"openssl 签名失败：{r.stderr.strip()}")
        return sig_file.read_bytes()


def _write(path: Path, envelope: dict) -> None:
    path.write_text(
        json.dumps(envelope, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", required=True, help="私钥 PEM 路径（本地保管，绝不进仓）")
    ap.add_argument("--in", dest="infile", required=True, help="transition JSON")
    ap.add_argument("--attest", action="store_true", help="验证者 counter-sign attestation 模式")
    ap.add_argument("--agent-id", default=None, help="attest 模式：验证者 agent_id")
    ap.add_argument("--key-id", default=None, help="attest 模式：验证者 key_id")
    ap.add_argument("--attested-at", default=None, help="attest 模式：ISO 8601 时间（默认当前 UTC）")
    args = ap.parse_args()

    path = Path(args.infile)
    try:
        envelope = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"输入 envelope 读取失败：{exc}", file=sys.stderr)
        return 2

    try:
        if not args.attest:
            had_attestation = envelope.pop("attestation", None) is not None
            data = canonical_bytes(envelope)
            envelope["signature"]["value"] = b64url_encode(_openssl_sign(args.key, data))
            _write(path, envelope)
            note = "（旧 attestation 已移除，需验证者重新 counter-sign）" if had_attestation else ""
            print(f"已签名：{path}（transition_id={envelope.get('transition_id')}）{note}")
            return 0

        # --- attestation mode ---
        if not args.agent_id or not args.key_id:
            print("attest 模式必须提供 --agent-id 与 --key-id", file=sys.stderr)
            return 2
        verdict = (envelope.get("verification") or {}).get("verdict")
        if verdict not in ("VERIFIED_CHANGE", "VERIFIED_NO_CHANGE"):
            print(f"attestation 仅适用于 VERIFIED_* transition（实际 verdict={verdict!r}）", file=sys.stderr)
            return 2
        signer_agent = (envelope.get("identity") or {}).get("agent")
        if args.agent_id == signer_agent:
            print("attester 不能是签名者本人（禁止自验）", file=sys.stderr)
            return 2
        verified_by = (envelope.get("verification") or {}).get("verified_by")
        receipt_by = (envelope.get("receipt") or {}).get("verified_by")
        if verified_by != args.agent_id or receipt_by != args.agent_id:
            print(
                "verified_by 必须预先填验证者 agent_id 且与 receipt 一致"
                f"（verification={verified_by!r}，receipt={receipt_by!r}，attester={args.agent_id!r}）；"
                "请签名者改好后重新签名再交验证者",
                file=sys.stderr,
            )
            return 2
        digest = transition_digest(envelope)  # requires signer signature.value
        attestation = {
            "attester_agent": args.agent_id,
            "attester_key_id": args.key_id,
            "transition_id": envelope.get("transition_id"),
            "verdict": verdict,
            "transition_digest": digest,
            "attested_at": args.attested_at
            or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "signature": {"algorithm": "ed25519", "value": ""},
        }
        payload = attestation_payload_bytes(attestation)
        attestation["signature"]["value"] = b64url_encode(_openssl_sign(args.key, payload))
        envelope["attestation"] = attestation
        _write(path, envelope)
        print(
            f"已 counter-sign attestation：{path}"
            f"（attester={args.agent_id}，transition_id={envelope.get('transition_id')}）"
        )
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"签名失败：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

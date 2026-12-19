"""RFC 3161 timestamp integration."""
from __future__ import annotations

import os
from dataclasses import dataclass

try:
    from rfc3161ng import RemoteTimestamper
except ImportError:  # pragma: no cover - optional infrastructure dependency
    RemoteTimestamper = None


@dataclass(frozen=True)
class TimestampResult:
    verified: bool
    token: bytes | None
    timestamped_at: str | None
    policy_oid: str | None
    error: str | None = None


def timestamp_sha256(content_sha256: str) -> TimestampResult:
    tsa_url = os.getenv("RFC3161_TSA_URL", "").strip()
    if not tsa_url:
        return TimestampResult(False, None, None, None, "RFC3161_TSA_URL no configurada")
    if RemoteTimestamper is None:
        return TimestampResult(False, None, None, None, "rfc3161ng no instalado")
    if len(content_sha256) != 64:
        return TimestampResult(False, None, None, None, "content_sha256 invalido")
    try:
        digest = bytes.fromhex(content_sha256)
        cafile = os.getenv("RFC3161_CA_FILE") or None
        certificate = os.getenv("RFC3161_CERTIFICATE_FILE") or None
        tsa_policy = os.getenv("RFC3161_POLICY_OID") or None
        timestamp = RemoteTimestamper(
            tsa_url,
            cafile=cafile,
            certificate=certificate,
            hashname="sha256",
            include_tsa_certificate=True,
            timeout=int(os.getenv("RFC3161_TIMEOUT_SECONDS", "15")),
            tsa_policy_id=tsa_policy,
        )
        token = timestamp.timestamp(
            digest=digest,
            include_tsa_certificate=True,
            tsa_policy_id=tsa_policy,
        )
        checked = timestamp.check(digest=digest, tst=token)
        return TimestampResult(
            verified=bool(checked),
            token=token,
            timestamped_at=getattr(checked, "gmt_time", None),
            policy_oid=getattr(checked, "policy_id", None),
        )
    except Exception as exc:
        return TimestampResult(
            False,
            None,
            None,
            None,
            f"Fallo TSA RFC 3161: {type(exc).__name__}: {exc}",
        )

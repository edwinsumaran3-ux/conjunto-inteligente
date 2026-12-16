"""Ed25519 signing + canonical payload hashing.

Canonicalization: RFC 8785 (JCS) -> SHA-256 -> Ed25519 sign -> JWS-compact
stored alongside the design record. Verification re-derives the payload
from the artifact set, guaranteeing tamper-evidence of DXF + memo + report.
"""
from __future__ import annotations
import base64, hashlib, os
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey, Ed25519PublicKey)
from cryptography.hazmat.primitives import serialization
try:
    from canonicaljson import encode_canonical_json   # RFC 8785 JCS
except ImportError:  # pragma: no cover - fallback keeps JCS-compatible output
    import json as _json
    def encode_canonical_json(obj):
        return _json.dumps(obj, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False).encode("utf-8")


def canonical_dumps(obj) -> bytes:
    return encode_canonical_json(obj)


def artifact_digest(*blobs: bytes) -> str:
    h = hashlib.sha256()
    for b in blobs:
        h.update(len(b).to_bytes(8, "big"))
        h.update(b)
    return h.hexdigest()


class SigningService:
    def __init__(self, priv_path: str, pub_path: str, org_did: str):
        if os.path.exists(priv_path):
            with open(priv_path, "rb") as f:
                self._priv = serialization.load_pem_private_key(f.read(), password=None)
        else:
            self._priv = Ed25519PrivateKey.generate()
            os.makedirs(os.path.dirname(priv_path), exist_ok=True)
            with open(priv_path, "wb") as f:
                f.write(self._priv.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption()))
            pub = self._priv.public_key().public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo)
            with open(pub_path, "wb") as f:
                f.write(pub)
        with open(pub_path, "rb") as f:
            self._pub = serialization.load_pem_public_key(f.read())
        self.org_did = org_did

    @property
    def public_key_pem(self) -> bytes:
        return self._pub.public_bytes(serialization.Encoding.PEM,
                                      serialization.PublicFormat.SubjectPublicKeyInfo)

    def build_payload(self, *, project_id: str, design_id: str, revision: str,
                      license_no: str, engineer: str, digest: str) -> bytes:
        return canonical_dumps({
            "@context": "https://w3id.org/security/v2",
            "type": "ProfessionalApproval",
            "issuer": self.org_did,
            "project": str(project_id),
            "design": design_id,
            "revision": revision,
            "license": license_no,
            "engineer": engineer,
            "artifactDigest": digest,
        })

    def sign(self, payload: bytes) -> str:
        """JWS-compact, EdDSA/Ed25519: header.payload.signature."""
        import json as _json
        header = base64.urlsafe_b64encode(
            _json.dumps({"alg": "EdDSA", "typ": "JWS",
                         "kid": self.org_did}).encode()).rstrip(b"=").decode()
        b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
        return f"{header}.{b64(payload)}.{b64(self._priv.sign(payload))}"

    def verify(self, jws: str, expected_payload: bytes) -> bool:
        try:
            _header, payload_b64, sig_b64 = jws.split(".")
            def unb64(s: str) -> bytes:
                return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
            if unb64(payload_b64) != expected_payload:
                return False
            self._pub.verify(unb64(sig_b64), unb64(payload_b64))
            return True
        except Exception:
            return False

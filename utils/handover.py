import base64
import hashlib
import hmac
import secrets

from cryptography.fernet import Fernet

from flask import current_app


def _secret_key() -> bytes:
    secret_key = current_app.config.get("SECRET_KEY")
    if not secret_key:
        raise RuntimeError("SECRET_KEY must be configured for handover codes.")
    if isinstance(secret_key, str):
        return secret_key.encode("utf-8")
    return secret_key


def _derived_key(purpose: bytes) -> bytes:
    key_material = hashlib.sha256(
        purpose + b":" + _secret_key()
    ).digest()
    return base64.urlsafe_b64encode(key_material)


def _code_hash(code: str) -> str:
    return hmac.new(
        _derived_key(b"findit-handover-hash-v1"),
        code.encode("ascii"),
        hashlib.sha256
    ).hexdigest()


def generate_handover_code(claim_id: int) -> tuple[str, str, str]:
    code = f"{secrets.randbelow(1_000_000):06d}"
    encrypted_code = Fernet(
        _derived_key(b"findit-handover-encryption-v1")
    ).encrypt(f"{claim_id}:{code}".encode("ascii")).decode("ascii")
    return code, _code_hash(code), encrypted_code


def verify_handover_code(code: str, stored_hash: str) -> bool:
    return hmac.compare_digest(_code_hash(code), stored_hash)


def decrypt_handover_code(claim_id: int, encrypted_code: str) -> str:
    decrypted = Fernet(
        _derived_key(b"findit-handover-encryption-v1")
    ).decrypt(encrypted_code.encode("ascii")).decode("ascii")
    stored_claim_id, code = decrypted.split(":", maxsplit=1)
    if stored_claim_id != str(claim_id):
        raise ValueError("Handover code is associated with a different claim.")
    return code

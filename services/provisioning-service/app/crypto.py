from __future__ import annotations

import base64
import os

import boto3
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import Settings


class EncryptionError(RuntimeError):
    pass


class ArtifactCipher:
    """Encrypts plans and ExternalIds before they enter the application database.

    Development uses Fernet. Production uses a KMS-generated data key and AES-GCM
    envelope encryption; the KMS ciphertext, nonce and encrypted payload travel
    together, while plaintext key material remains only in worker memory.
    """

    def __init__(self, settings: Settings):
        self.settings = settings
        self._fernet = None
        if settings.app_env != "production":
            try:
                self._fernet = Fernet(settings.plan_encryption_key.encode("ascii"))
            except Exception as exc:
                raise EncryptionError("PROVISIONING_PLAN_ENCRYPTION_KEY is not a valid Fernet key") from exc

    def encrypt(self, plaintext: bytes) -> str:
        if self.settings.app_env != "production":
            assert self._fernet is not None
            return "fernet:" + self._fernet.encrypt(plaintext).decode("ascii")
        if not self.settings.kms_key_id:
            raise EncryptionError("KMS key is not configured")
        try:
            generated = boto3.client("kms").generate_data_key(KeyId=self.settings.kms_key_id, KeySpec="AES_256")
            key = generated["Plaintext"]
            nonce = os.urandom(12)
            ciphertext = AESGCM(key).encrypt(nonce, plaintext, b"byoc-provisioning-v0.9")
            return "kms:" + ":".join((
                base64.b64encode(generated["CiphertextBlob"]).decode("ascii"),
                base64.b64encode(nonce).decode("ascii"),
                base64.b64encode(ciphertext).decode("ascii"),
            ))
        except Exception as exc:
            raise EncryptionError("Could not encrypt provisioning artifact with KMS") from exc

    def decrypt(self, value: str) -> bytes:
        try:
            scheme, payload = value.split(":", 1)
            if scheme == "fernet" and self.settings.app_env != "production":
                assert self._fernet is not None
                return self._fernet.decrypt(payload.encode("ascii"))
            if scheme == "kms" and self.settings.app_env == "production":
                encrypted_key, nonce, ciphertext = payload.split(":", 2)
                response = boto3.client("kms").decrypt(CiphertextBlob=base64.b64decode(encrypted_key))
                return AESGCM(response["Plaintext"]).decrypt(
                    base64.b64decode(nonce), base64.b64decode(ciphertext), b"byoc-provisioning-v0.9"
                )
        except Exception as exc:
            raise EncryptionError("Provisioning artifact could not be decrypted") from exc
        raise EncryptionError("Provisioning artifact encryption scheme is not allowed in this environment")

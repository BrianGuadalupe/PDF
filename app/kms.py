"""Cloud KMS helpers for encrypting/decrypting OAuth tokens at rest."""
import base64

from google.cloud import kms

from .config import Settings

# Lazy client — instantiated once per process
_client: kms.KeyManagementServiceClient | None = None


def _get_client() -> kms.KeyManagementServiceClient:
    global _client
    if _client is None:
        _client = kms.KeyManagementServiceClient()
    return _client


def encrypt(plaintext: str, settings: Settings) -> str:
    """Encrypt a string with KMS. Returns a base64-encoded ciphertext."""
    client = _get_client()
    response = client.encrypt(
        request={
            "name": settings.kms_key_resource_name,
            "plaintext": plaintext.encode(),
        }
    )
    return base64.b64encode(response.ciphertext).decode()


def decrypt(ciphertext_b64: str, settings: Settings) -> str:
    """Decrypt a base64-encoded KMS ciphertext. Returns the original string."""
    client = _get_client()
    ciphertext = base64.b64decode(ciphertext_b64)
    response = client.decrypt(
        request={
            "name": settings.kms_key_resource_name,
            "ciphertext": ciphertext,
        }
    )
    return response.plaintext.decode()

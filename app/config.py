"""Application settings loaded from environment variables."""
from functools import lru_cache
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # ── Google OAuth ─────────────────────────────────────────────────────
    google_client_id: str
    google_client_secret: str
    # Comma-separated allowed domains, e.g. "camper.com"
    allowed_domains: str = "camper.com"

    # ── GCP Project ──────────────────────────────────────────────────────
    gcp_project_id: str
    gcp_region: str = "europe-west1"

    # ── Cloud KMS (encrypt OAuth tokens at rest) ─────────────────────────
    kms_key_ring: str = "pdf-toolkit"
    kms_key_name: str = "oauth-tokens"
    # Full resource name is built in kms.py from the above fields

    # ── Firestore ────────────────────────────────────────────────────────
    firestore_collection: str = "users"

    # ── Document AI ──────────────────────────────────────────────────────
    docai_processor_id: str = ""   # set after creating processor in GCP
    docai_location: str = "eu"     # Document AI processor location

    # ── Session ──────────────────────────────────────────────────────────
    session_secret: str           # random 32-byte hex, generated at deploy
    session_cookie: str = "pdfkit_session"
    session_max_age: int = 86400  # 24 h

    # ── App ──────────────────────────────────────────────────────────────
    app_base_url: str = "http://localhost:8080"
    debug: bool = False

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

    @property
    def allowed_domain_list(self) -> list[str]:
        return [d.strip().lower() for d in self.allowed_domains.split(",")]

    @property
    def kms_key_resource_name(self) -> str:
        return (
            f"projects/{self.gcp_project_id}"
            f"/locations/{self.gcp_region}"
            f"/keyRings/{self.kms_key_ring}"
            f"/cryptoKeys/{self.kms_key_name}"
        )

    @property
    def oauth_redirect_uri(self) -> str:
        return f"{self.app_base_url}/auth/google/callback"


@lru_cache
def get_settings() -> Settings:
    return Settings()

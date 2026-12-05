"""Centralized application settings loaded from environment / .env."""

from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_rate_limit_sleep: int = 18

    database_url: str = f"sqlite:///{(BASE_DIR / 'transai.db').as_posix()}"
    storage_dir: str = str(BASE_DIR / "data" / "pdfs")
    app_password: str = ""
    allowed_emails: str = ""
    session_secret: str = ""

    # Free Cloud PDF Storage via Supabase Storage (1 GB Free Tier — persists PDFs on Render Free)
    supabase_url: str = ""
    supabase_key: str = ""
    supabase_bucket: str = "transai-pdfs"

    # Outgoing Email / SMTP (Gmail App Password = $0/mes)
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    notify_email_to: str = ""

    # Incoming Read-Only IMAP for Broker Receipts (strictly whitelisted senders only)
    imap_host: str = "imap.gmail.com"
    imap_port: int = 993
    imap_user: str = ""
    imap_password: str = ""
    trusted_broker_domains: str = (
        "larrainvial.com,banchile.cl,btgpactual.com,itau.cl,santander.cl,"
        "bci.cl,renta4.cl,racional.cl,security.cl,bice.cl,dcv.cl,bolsadesantiago.com"
    )

    @property
    def normalized_database_url(self) -> str:
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://") :]
        return url

    @property
    def storage_path(self) -> Path:
        p = Path(self.storage_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def email_configured(self) -> bool:
        return bool(self.smtp_user.strip() and self.smtp_password.strip() and self.notify_email_to.strip())

    @property
    def effective_imap_user(self) -> str:
        return (self.imap_user or self.smtp_user).strip()

    @property
    def effective_imap_password(self) -> str:
        return (self.imap_password or self.smtp_password).strip()

    @property
    def imap_configured(self) -> bool:
        return bool(self.effective_imap_user and self.effective_imap_password)

    @property
    def broker_domains_list(self) -> List[str]:
        return [d.strip().lower() for d in self.trusted_broker_domains.split(",") if d.strip()]

    @property
    def supabase_storage_configured(self) -> bool:
        return bool(self.supabase_url.strip() and self.supabase_key.strip() and self.supabase_bucket.strip())

    @property
    def allowed_emails_list(self) -> List[str]:
        return [e.strip().lower() for e in self.allowed_emails.split(",") if e.strip()]

    @property
    def auth_enabled(self) -> bool:
        return bool(self.allowed_emails_list or self.app_password.strip())


settings = Settings()

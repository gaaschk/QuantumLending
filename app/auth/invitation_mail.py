"""Administrator-managed SMTP settings and optional invitation delivery."""

from dataclasses import dataclass, field
from email.headerregistry import Address
from email.message import EmailMessage
import os
import smtplib
import ssl
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from sqlalchemy import CheckConstraint, Integer, String, Text
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base


class InvitationSMTPSettings(Base):
    __tablename__ = "invitation_smtp_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_invitation_smtp_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    host: Mapped[str] = mapped_column(String(253))
    port: Mapped[int] = mapped_column(Integer)
    username: Mapped[str] = mapped_column(String(254))
    sender: Mapped[str] = mapped_column(String(254))
    password_ciphertext: Mapped[str] = mapped_column(Text)


def relay_allowlist() -> frozenset[str]:
    return frozenset(x.strip().lower() for x in os.getenv("LOS_INVITE_SMTP_ALLOWED_RELAYS", "").split(",") if x.strip())


def cipher() -> Fernet:
    return Fernet(os.environ.get("LOS_INVITE_SETTINGS_KEY", "").encode("ascii"))


def valid_credential(value: str) -> bool:
    # smtplib's built-in SMTP authentication mechanisms encode credentials as ASCII.
    return value.isascii() and value.isprintable()


@dataclass(frozen=True)
class InvitationMailer:
    host: str
    port: int
    username: str
    password: str = field(repr=False)
    sender: Address
    origin: str

    @classmethod
    def configured(cls, db: Session) -> "InvitationMailer":
        return cls.from_settings(db.get(InvitationSMTPSettings, 1))

    @classmethod
    def from_settings(cls, saved: InvitationSMTPSettings | None) -> "InvitationMailer":
        if saved is None or not saved.password_ciphertext:
            raise ValueError("Invitation email is not configured")
        host, port, username, sender = saved.host, saved.port, saved.username, saved.sender
        if f"{host}:{port}" not in relay_allowlist():
            raise ValueError("Saved relay not approved")
        password = cipher().decrypt(saved.password_ciphertext.encode("ascii")).decode("utf-8")
        if not (valid_credential(username) and valid_credential(password)):
            raise ValueError("Invalid SMTP credentials")
        origin = os.environ.get("LOS_AUTH_ORIGIN", "")
        url = urlsplit(origin)
        if (url.scheme != "https" or not url.hostname or url.username is not None
                or url.password is not None or url.path or url.query or url.fragment
                or url.geturl() != origin or not 1 <= port <= 65535):
            raise ValueError("Invalid invitation email configuration")
        _ = url.port
        return cls(host, port, username, password, Address(addr_spec=sender), origin)

    def send(self, recipient: Address, token: str) -> bool:
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = recipient
        message["Subject"] = "Your QuantumLending invitation"
        message.set_content(
            "You have been invited to the QuantumLending demo.\n\n"
            f"Open {self.origin}/ and select Accept an invitation.\n"
            f"Enter this one-time token: {token}\n\n"
            "The token expires in 24 hours. Do not forward this message.\n"
            "If you were not expecting this invitation, ignore it.\n"
        )
        try:
            with smtplib.SMTP_SSL(self.host, self.port, timeout=8, context=ssl.create_default_context()) as smtp:
                smtp.login(self.username, self.password)
                return not smtp.send_message(message)
        except (OSError, smtplib.SMTPException, UnicodeError):
            return False

from email.headerregistry import Address
import smtplib

from app.auth.invitation_mail import InvitationMailer


def test_authenticated_tls_invitation_does_not_put_token_in_url(monkeypatch):
    mailer = InvitationMailer("smtp.example.test", 465, "user", "synthetic",
                              Address(addr_spec="sender@example.test"), "https://lending.example.test")
    sent = []

    class SMTP:
        def __init__(self, host, port, *, timeout, context):
            assert (host, port, timeout) == ("smtp.example.test", 465, 8)
            assert context.check_hostname

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def login(self, username, password):
            assert (username, password) == ("user", "synthetic")

        def send_message(self, message):
            sent.append(message)
            return {}

    monkeypatch.setattr(smtplib, "SMTP_SSL", SMTP)
    recipient = Address(addr_spec="test@example.test")
    assert mailer.send(recipient, "one-time-token")
    assert sent[0]["To"].addresses == (recipient,)
    assert "https://lending.example.test/ and select" in sent[0].get_content()
    assert "Enter this one-time token: one-time-token" in sent[0].get_content()

    def unavailable(*args, **kwargs):
        raise smtplib.SMTPException("private provider error")

    monkeypatch.setattr(smtplib, "SMTP_SSL", unavailable)
    assert not mailer.send(recipient, "one-time-token")


    def unsupported_encoding(*args, **kwargs):
        "café".encode("ascii")

    monkeypatch.setattr(SMTP, "login", unsupported_encoding)
    monkeypatch.setattr(smtplib, "SMTP_SSL", SMTP)
    assert not mailer.send(recipient, "one-time-token")

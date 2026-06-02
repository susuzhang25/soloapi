from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings as django_settings
from django.core.mail import EmailMessage
from django.core.mail.backends.smtp import EmailBackend
from django.utils import timezone

from apps.payment.models import PaymentSettings
from apps.users.models import EmailVerificationCode

VALID_EMAIL_PURPOSES = {"register", "login"}


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def smtp_configured(settings: PaymentSettings | None = None) -> bool:
    settings = settings or PaymentSettings.load()
    return bool(settings.smtp_enabled and settings.smtp_host and settings.smtp_port and settings.smtp_from_email)


def generate_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_code(email: str, purpose: str, code: str) -> str:
    raw = f"{normalize_email(email)}:{purpose}:{code}:{django_settings.SECRET_KEY}"
    return hashlib.sha256(raw.encode()).hexdigest()


def create_verification_code(email: str, purpose: str, code: str | None = None) -> tuple[EmailVerificationCode, str]:
    email = normalize_email(email)
    if purpose not in VALID_EMAIL_PURPOSES:
        raise ValueError("Unsupported email verification purpose")
    code = code or generate_code()
    expires_at = timezone.now() + timedelta(minutes=10)
    EmailVerificationCode.objects.filter(email__iexact=email, purpose=purpose, consumed_at__isnull=True).update(
        consumed_at=timezone.now()
    )
    record = EmailVerificationCode.objects.create(
        email=email,
        purpose=purpose,
        code_hash=hash_code(email, purpose, code),
        expires_at=expires_at,
    )
    return record, code


def verify_email_code(email: str, purpose: str, code: str) -> None:
    email = normalize_email(email)
    record = (
        EmailVerificationCode.objects.filter(email__iexact=email, purpose=purpose, consumed_at__isnull=True)
        .order_by("-created_at")
        .first()
    )
    if not record or record.expires_at <= timezone.now():
        raise ValueError("Verification code is invalid or expired")
    if record.attempts >= 5:
        raise ValueError("Verification code has too many failed attempts")
    expected = hash_code(email, purpose, code.strip())
    if not secrets.compare_digest(expected, record.code_hash):
        record.attempts += 1
        record.save(update_fields=["attempts", "updated_at"])
        raise ValueError("Verification code is invalid or expired")
    record.consumed_at = timezone.now()
    record.save(update_fields=["consumed_at", "updated_at"])


def build_email_backend(settings: PaymentSettings) -> EmailBackend:
    encryption = (settings.smtp_encryption or "").lower()
    return EmailBackend(
        host=settings.smtp_host,
        port=settings.smtp_port,
        username=settings.smtp_username or None,
        password=settings.smtp_password or None,
        use_tls=encryption == "starttls",
        use_ssl=encryption == "ssl",
        timeout=15,
    )


def send_verification_email(email: str, purpose: str, code: str, settings: PaymentSettings | None = None) -> None:
    settings = settings or PaymentSettings.load()
    if not smtp_configured(settings):
        raise ValueError("SMTP email provider is not configured")
    subject = "SoloAPI verification code"
    purpose_label = "register" if purpose == "register" else "sign in"
    body = (
        f"Your SoloAPI verification code is {code}.\n\n"
        f"Use it to {purpose_label}. This code expires in 10 minutes."
    )
    from_email = settings.smtp_from_email
    if settings.smtp_from_name:
        from_email = f"{settings.smtp_from_name} <{settings.smtp_from_email}>"
    message = EmailMessage(
        subject=subject,
        body=body,
        from_email=from_email,
        to=[normalize_email(email)],
        connection=build_email_backend(settings),
    )
    message.send(fail_silently=False)

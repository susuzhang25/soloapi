from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

import httpx
from django.conf import settings as django_settings
from django.utils.html import escape
from django.utils import timezone

from apps.payment.models import PaymentSettings
from apps.users.models import EmailVerificationCode

VALID_EMAIL_PURPOSES = {"register", "login"}
EMAIL_CODE_EXPIRES_MINUTES = 5


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def resend_configured(settings: PaymentSettings | None = None) -> bool:
    settings = settings or PaymentSettings.load()
    return bool(settings.resend_enabled and settings.resend_api_key and settings.resend_from_email)


def smtp_configured(settings: PaymentSettings | None = None) -> bool:
    return resend_configured(settings)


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
    expires_at = timezone.now() + timedelta(minutes=EMAIL_CODE_EXPIRES_MINUTES)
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


def send_verification_email(
    email: str,
    purpose: str,
    code: str,
    settings: PaymentSettings | None = None,
    *,
    product_name: str = "SoloAPI",
    expires_minutes: int = EMAIL_CODE_EXPIRES_MINUTES,
) -> None:
    settings = settings or PaymentSettings.load()
    if not resend_configured(settings):
        raise ValueError("Resend email provider is not configured")
    brand = (product_name or "SoloAPI").strip() or "SoloAPI"
    safe_brand = escape(brand)
    grouped_code = " ".join(code[i : i + 3] for i in range(0, len(code), 3))
    purpose_label = "注册" if purpose == "register" else "登录"
    english_purpose = "register" if purpose == "register" else "sign in"
    subject = f"{brand} 验证码"
    text = (
        f"{brand} 验证码：{grouped_code}\n\n"
        f"用于{purpose_label}，{expires_minutes} 分钟内有效。\n"
        f"If you did not request this code, you can ignore this email."
    )
    html = (
        "<div style=\"margin:0;padding:24px;background:#f6f8fb;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;color:#0f172a;\">"
        "<div style=\"max-width:520px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:16px;padding:28px;\">"
        f"<div style=\"font-size:14px;color:#64748b;margin-bottom:8px;\">{safe_brand}</div>"
        f"<h1 style=\"font-size:22px;line-height:1.3;margin:0 0 16px;\">{purpose_label}验证码</h1>"
        f"<p style=\"font-size:14px;line-height:1.7;margin:0 0 18px;color:#475569;\">请使用下面的验证码完成{purpose_label}。验证码将在 {expires_minutes} 分钟后失效。</p>"
        "<div style=\"letter-spacing:8px;font-size:34px;font-weight:700;line-height:1;text-align:center;background:#f8fafc;border:1px solid #dbe3ef;border-radius:14px;padding:20px 12px;margin:20px 0;color:#111827;\">"
        f"{escape(grouped_code)}"
        "</div>"
        "<p style=\"font-size:12px;line-height:1.6;margin:18px 0 0;color:#94a3b8;\">如果不是你本人操作，可以忽略这封邮件。"
        f" This code lets you {english_purpose} and expires in {expires_minutes} minutes.</p>"
        "</div></div>"
    )
    from_email = settings.resend_from_email
    sender_name = brand.replace("\r", " ").replace("\n", " ").strip()
    if sender_name:
        from_email = f"{sender_name} <{settings.resend_from_email}>"
    try:
        response = httpx.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {settings.resend_api_key}",
                "Content-Type": "application/json",
                "User-Agent": "SoloAPI/1.0",
            },
            json={
                "from": from_email,
                "to": [normalize_email(email)],
                "subject": subject,
                "html": html,
                "text": text,
            },
            timeout=15,
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text[:500] if exc.response is not None else str(exc)
        raise ValueError(f"Resend email send failed: {detail}") from exc
    except httpx.HTTPError as exc:
        raise ValueError(f"Resend email send failed: {exc}") from exc

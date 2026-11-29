"""
Transactional email (password reset, verification, reminders).

Backend is chosen with EMAIL_BACKEND:
  * "console" (default) - development: logs the message. In production the body is NOT logged
                          (it contains one-time links); only a "not configured" warning is.
  * "smtp"              - sends through any SMTP server (SES, SendGrid, Mailgun, Gmail, ...).
                          Needs SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASSWORD, EMAIL_FROM.
  * "memory"            - tests: stores messages in OUTBOX.
"""
import logging
import os
import smtplib
from email.message import EmailMessage
from typing import List

from config import config

logger = logging.getLogger("habit_crm.email")

OUTBOX: List[dict] = []  # used by the "memory" backend (tests)

APP_NAME = "Habit CRM"


def get_base_url(request=None) -> str:
    """Public base URL used in links inside emails.

    Prefer APP_BASE_URL. Falling back to the request's Host header is only allowed outside
    production, because a forged Host header could otherwise poison reset links.
    """
    configured = os.getenv("APP_BASE_URL", "").strip().rstrip("/")
    if configured:
        return configured
    if config.is_production() or request is None:
        raise RuntimeError("APP_BASE_URL must be set in production to build links for emails")
    return str(request.base_url).rstrip("/")


def send_email(to: str, subject: str, text: str, html: str = None, headers: dict = None) -> bool:
    """Sends one email. Never raises: failures are logged and reported via the return value."""
    backend = os.getenv("EMAIL_BACKEND", "console").lower()
    try:
        if backend == "memory":
            OUTBOX.append({"to": to, "subject": subject, "text": text, "html": html, "headers": headers or {}})
            return True

        if backend == "smtp":
            host = os.getenv("SMTP_HOST")
            if not host:
                logger.error("EMAIL_BACKEND=smtp but SMTP_HOST is not set")
                return False
            msg = EmailMessage()
            msg["From"] = os.getenv("EMAIL_FROM", f"{APP_NAME} <no-reply@localhost>")
            msg["To"] = to
            msg["Subject"] = subject
            for key, value in (headers or {}).items():
                msg[key] = value
            msg.set_content(text)
            if html:
                msg.add_alternative(html, subtype="html")
            port = int(os.getenv("SMTP_PORT", "587"))
            use_ssl = os.getenv("SMTP_SSL", "").lower() in ("1", "true", "yes") or port == 465
            smtp_cls = smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
            with smtp_cls(host, port, timeout=15) as smtp:
                if not use_ssl and os.getenv("SMTP_STARTTLS", "true").lower() in ("1", "true", "yes"):
                    smtp.starttls()
                if os.getenv("SMTP_USER"):
                    smtp.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD", ""))
                smtp.send_message(msg)
            return True

        # console backend
        if config.is_production():
            logger.warning("Email to %s (%s) not sent: EMAIL_BACKEND is not configured", _mask(to), subject)
            return False
        logger.info("EMAIL to=%s subject=%s\n%s", to, subject, text)
        return True
    except Exception:
        logger.exception("Failed to send email to %s", _mask(to))
        return False


def _mask(address: str) -> str:
    name, _, domain = address.partition("@")
    return f"{name[:1]}***@{domain}"


def _wrap_html(title: str, body_html: str) -> str:
    return (
        '<div style="font-family:Inter,Arial,sans-serif;max-width:480px;margin:auto;padding:24px;'
        'background:#0f172a;color:#e2e8f0;border-radius:12px">'
        f'<h2 style="margin-top:0;color:#10b981">⚡ {APP_NAME}</h2><h3>{title}</h3>{body_html}'
        '<p style="color:#94a3b8;font-size:12px;margin-top:24px">If you did not request this, you can ignore this email.</p>'
        "</div>"
    )


def _button(url: str, label: str) -> str:
    return (f'<p><a href="{url}" style="display:inline-block;background:#10b981;color:#052e16;'
            f'padding:12px 20px;border-radius:8px;text-decoration:none;font-weight:600">{label}</a></p>'
            f'<p style="color:#94a3b8;font-size:12px;word-break:break-all">Or paste this link: {url}</p>')


def send_password_reset_email(to: str, link: str, ttl_minutes: int) -> bool:
    text = (f"We received a request to reset your {APP_NAME} password.\n\n"
            f"Reset it here (valid for {ttl_minutes} minutes, one use only):\n{link}\n\n"
            "If you did not request this, you can ignore this email - your password will not change.")
    html = _wrap_html("Reset your password", f"<p>This link is valid for {ttl_minutes} minutes and works once.</p>"
                      + _button(link, "Choose a new password"))
    return send_email(to, f"Reset your {APP_NAME} password", text, html)


def send_verification_email(to: str, link: str, ttl_hours: int) -> bool:
    text = (f"Welcome to {APP_NAME}! Please confirm your email address:\n\n{link}\n\n"
            f"This link is valid for {ttl_hours} hours.")
    html = _wrap_html("Confirm your email", f"<p>Welcome! Confirm your address to secure your account and enable reminders. "
                      f"The link is valid for {ttl_hours} hours.</p>" + _button(link, "Confirm email"))
    return send_email(to, f"Confirm your {APP_NAME} email", text, html)

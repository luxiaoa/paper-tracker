"""Email delivery. Two backends: SMTP (any provider) and the Resend HTTP API."""

import logging
import re
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import List

import requests

from .config import Config


def split_recipients(mail_to: str) -> List[str]:
    return [item.strip() for item in mail_to.split(",") if item.strip()]


def send_email_resend(config: Config, subject: str, html_body: str) -> None:
    if not config.resend_api_key:
        raise RuntimeError("Missing RESEND_API_KEY.")
    recipients = split_recipients(config.mail_to)
    if not recipients:
        raise RuntimeError("MAIL_TO is empty.")

    logging.info("Sending email to %s via Resend API...", ", ".join(recipients))
    idempotency_key = f"paper-tracker-{datetime.now().strftime('%Y-%m-%d-%H-%M-%S')}"
    response = requests.post(
        "https://api.resend.com/emails",
        headers={
            "Authorization": f"Bearer {config.resend_api_key}",
            "Content-Type": "application/json",
            "Idempotency-Key": idempotency_key,
        },
        json={"from": config.mail_from, "to": recipients, "subject": subject, "html": html_body},
        timeout=60,
    )
    if response.status_code >= 400:
        raise RuntimeError(f"Resend email failed: HTTP {response.status_code}, {response.text}")
    logging.info("Email sent via Resend API.")


def send_email_smtp(config: Config, subject: str, html_body: str) -> None:
    recipients = split_recipients(config.mail_to)
    if not recipients:
        raise RuntimeError("MAIL_TO is empty.")
    if not config.smtp_user or not config.smtp_password:
        raise RuntimeError("SMTP_USER or SMTP_PASSWORD is empty.")

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = config.mail_from
    msg["To"] = ", ".join(recipients)
    msg.attach(MIMEText(re.sub(r"<[^>]+>", "", html_body), "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    logging.info("Sending email to %s via SMTP %s:%d...", ", ".join(recipients), config.smtp_host, config.smtp_port)
    if config.smtp_port == 465:
        with smtplib.SMTP_SSL(config.smtp_host, config.smtp_port, timeout=60) as server:
            server.login(config.smtp_user, config.smtp_password)
            server.sendmail(config.mail_from, recipients, msg.as_string())
    elif config.smtp_port == 587:
        with smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=60) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(config.smtp_user, config.smtp_password)
            server.sendmail(config.mail_from, recipients, msg.as_string())
    else:
        raise RuntimeError(f"Unsupported SMTP_PORT={config.smtp_port}. Use 465 or 587.")
    logging.info("Email sent via SMTP.")


def send_email(config: Config, subject: str, html_body: str) -> None:
    if config.email_backend == "resend":
        send_email_resend(config, subject, html_body)
    elif config.email_backend == "smtp":
        send_email_smtp(config, subject, html_body)
    else:
        raise RuntimeError(f"Unsupported EMAIL_BACKEND={config.email_backend}. Use 'smtp' or 'resend'.")

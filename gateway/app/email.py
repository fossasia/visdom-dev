# Copyright 2017-present, The Visdom Authors
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""Outbound email, through whichever SMTP relay the settings name.

The live deployment is meant to use Brevo. Until `SMTP_HOST` and `MAIL_FROM` are
set nothing is sent: `configured()` is false and `send()` logs what would have
gone out and returns False. Anything that must not act as though a message was
delivered checks `configured()`, or the result of `send()`, first.

Port 465 speaks TLS from the start; anything else upgrades with STARTTLS, which
is what Brevo recommends on 587.
"""

import logging
import smtplib
import ssl
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from email.utils import formataddr

from app.config import settings

logger = logging.getLogger("visdom.email")

_background = ThreadPoolExecutor(max_workers=2, thread_name_prefix="email")


def configured() -> bool:
    return bool(settings.SMTP_HOST.strip() and settings.MAIL_FROM.strip())


def _message(to: str, subject: str, body: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr((settings.MAIL_FROM_NAME, settings.MAIL_FROM))
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    return message


def send(to: str, subject: str, body: str) -> bool:
    """Send one message now. Returns whether it was handed to the relay."""
    if not configured():
        logger.info("[email not configured] would send %r to %s", subject, to)
        return False
    message = _message(to, subject, body)
    context = ssl.create_default_context()
    try:
        if settings.SMTP_PORT == 465:
            relay = smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10, context=context)
        else:
            relay = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10)
        with relay:
            if settings.SMTP_PORT != 465:
                relay.starttls(context=context)
            if settings.SMTP_USERNAME:
                relay.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
            relay.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        logger.error("could not send %r to %s: %s", subject, to, exc)
        return False
    return True


def send_later(to: str, subject: str, body: str) -> None:
    """Send without making the caller wait on the relay."""

    def report(future):
        exc = future.exception()
        if exc is not None:
            logger.error("could not send %r to %s", subject, to, exc_info=exc)

    _background.submit(send, to, subject, body).add_done_callback(report)


def send_workspace_invite_email(to_email: str, workspace_name: str, invite_url: str) -> None:
    send_later(
        to_email,
        f"You have been invited to {workspace_name} on Visdom",
        (
            f"You have been invited to join the workspace \"{workspace_name}\" on Visdom.\n\n"
            f"Sign in or create an account with this email address to accept:\n{invite_url}\n\n"
            "If you were not expecting this, you can ignore this message."
        ),
    )


def send_password_reset_email(to_email: str, reset_url: str, minutes: int) -> None:
    send_later(
        to_email,
        "Reset your Visdom password",
        (
            "Someone asked to reset the password for the Visdom account that uses this email address.\n\n"
            f"Choose a new password here within the next {minutes} minutes:\n{reset_url}\n\n"
            "The link works once. If you did not ask for this, you can ignore this message "
            "and your password stays as it is."
        ),
    )


def send_email_verification_email(to_email: str, verification_url: str, minutes: int) -> None:
    send_later(
        to_email,
        "Verify your Visdom email address",
        (
            "Please verify the email address for your Visdom account.\n\n"
            f"Use this link within the next {minutes} minutes:\n{verification_url}\n\n"
            "The link works once. If you did not create this account, you can ignore this message."
        ),
    )


def _one_line(value: str) -> str:
    """Header text, with line breaks flattened so a name cannot break the message."""
    return " ".join(str(value).split())


def send_retention_warning_email(
    to_email: str,
    workspace_name: str,
    days: int,
    envs: list,
    starts_on,
    url: str,
    warn_days: int,
    earlier=(),
) -> bool:
    """Send now, from the sweep's own thread, so the caller knows it went out.

    ``starts_on`` is the day enforcement may begin, not the day the files are
    deleted. Removal waits at least ``warn_days`` after this message, and also
    until ``starts_on`` when that day is still ahead. The subject is one line,
    because a workspace name with a line break would otherwise be an illegal
    header and the send would raise. ``envs`` are the environments this
    message is the first notice for. ``earlier`` were named in an earlier
    message, still go, and keep that message's date.
    """
    names = "\n".join(f"  - {env}" for env in envs)
    unit = "day" if warn_days == 1 else "days"
    grace = f"These are not removed until at least {warn_days} {unit} after this notice."
    if starts_on is not None:
        schedule = (
            f"Enforcement does not begin before {starts_on.isoformat()}. "
            f"{grace} The later of those is the earliest they can go."
        )
    else:
        schedule = grace
    if earlier:
        listed = "\n".join(f"  - {env}" for env in earlier)
        schedule += (
            f"\n\nThese were named in an earlier notice and can be removed on that notice's "
            f"schedule:\n\n{listed}"
        )
    return send(
        to_email,
        f"Old environments in {_one_line(workspace_name)} will be removed after notice",
        (
            f"Your plan keeps {days} days of work. These environments in "
            f"\"{workspace_name}\" are past that window, or will pass it "
            f"within this notice:\n\n{names}\n\n{schedule}\n\n"
            f"Open the workspace to save anything you want to keep:\n{url}"
        ),
    )


def build_share_link_url(link_id) -> str:
    return f"{settings.FRONTEND_URL}/share/{link_id}"

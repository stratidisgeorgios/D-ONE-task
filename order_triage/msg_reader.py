"""Read an Outlook .msg file into an Email (subject, body, sender address).

The sender *address* comes from the MAPI stream __substg1.0_0C1F, as the
assignment README describes; extract-msg's `msg.sender` only gives the display
name (e.g. "Beatrice Pesendorfer"). The filename is never returned.
"""

import unicodedata
from pathlib import Path

import extract_msg

from .models import Email

SENDER_STREAM = "__substg1.0_0C1F"


class MsgParseError(Exception):
    """The file could not be read as an email (a technical failure)."""


def read_msg(path: Path) -> Email:
    path = Path(path)
    try:
        msg = extract_msg.Message(str(path))
    except Exception as exc:  # missing file, not an OLE2 file, damaged streams...
        raise MsgParseError(
            f"could not read {path.name} as an Outlook .msg file ({type(exc).__name__}: {exc})"
        ) from exc
    try:
        subject = msg.subject or ""
        body = msg.body or ""
        sender = msg.getStringStream(SENDER_STREAM)
    except Exception as exc:
        raise MsgParseError(f"could not read the content of {path.name} ({type(exc).__name__}: {exc})") from exc
    finally:
        msg.close()

    subject, body = _clean(subject), _clean(body)
    if not subject.strip() and not body.strip():
        raise MsgParseError(f"{path.name} has neither a subject nor a body")
    sender = sender.strip() if isinstance(sender, str) and sender.strip() else None
    return Email(subject=subject, body=body, sender=sender)


def _clean(text: str) -> str:
    """Unify line endings and Unicode composition so the text rules see one form."""
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))

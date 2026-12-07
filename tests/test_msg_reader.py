"""Reading .msg files: subject, body and the sender address from the 0C1F stream."""

import pytest

from helpers import EMAIL_01, email_path
from order_triage.msg_reader import MsgParseError, read_msg


def test_reads_subject_body_sender():  # M1
    email = read_msg(email_path(EMAIL_01))
    assert email.subject == "Commande - CLT24592"
    # The address, not extract-msg's display name "Beatrice Pesendorfer".
    assert email.sender == "beatrice.pesendorfer@hotmail.de"
    assert email.body.startswith("Bonjour, je souhaite commander 4 paires")


def test_unreadable_file_raises_parse_error(tmp_path):  # M2
    broken = tmp_path / "broken.msg"  # deliberately fake file
    broken.write_bytes(b"not an outlook message")
    with pytest.raises(MsgParseError, match="broken.msg"):
        read_msg(broken)
    with pytest.raises(MsgParseError):
        read_msg(tmp_path / "missing.msg")

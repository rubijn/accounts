"""Gmail: a mailbox read and written with an app password."""
import imaplib

from . import base


def check(fields, secrets) -> base.Result:
    try:
        mailbox = imaplib.IMAP4_SSL("imap.gmail.com", timeout=base.TIMEOUT)
    except OSError as error:
        raise base.Unreachable(type(error).__name__) from None
    try:
        mailbox.login(str(fields["address"]), secrets["app_password"].replace(" ", ""))
    except imaplib.IMAP4.error as error:
        if "AUTHENTICATIONFAILED" in str(error).upper():
            return base.Result(base.REFUSED, "address or app password refused")
        return base.Result(base.ERROR, "IMAP login refused for another reason")
    finally:
        try:
            mailbox.logout()
        except (OSError, imaplib.IMAP4.error):
            pass
    return base.Result(base.OK, can=("read", "send"))


SERVICE = base.Service(
    name="gmail",
    secrets=("app_password",),
    fields=("address",),
    required=("address",),
    env={"GMAIL_ADDRESS": "address", "GMAIL_APP_PASSWORD": "app_password"},
    check=check,
    page="https://myaccount.google.com/apppasswords",
)

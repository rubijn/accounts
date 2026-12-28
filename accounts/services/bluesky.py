"""Bluesky: one account, with an app password."""
from . import base


def check(fields, secrets) -> base.Result:
    # Opening a session publishes nothing; the answer (tokens) is not kept.
    response = base.call("https://bsky.social/xrpc/com.atproto.server.createSession",
                         body={"identifier": str(fields["handle"]), "password": secrets["app_password"]})
    return base.verdict(response, can=("publish",))


SERVICE = base.Service(
    name="bluesky",
    secrets=("app_password",),
    fields=("handle",),
    required=("handle",),
    env={"BLUESKY_HANDLE": "handle", "BLUESKY_APP_PASSWORD": "app_password"},
    check=check,
    page="https://bsky.app/settings/app-passwords",
)

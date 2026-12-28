"""Raindrop.io: the test token of an app of your account, which reads and writes your bookmarks."""
from . import base


def check(fields, secrets) -> base.Result:
    return base.verdict(base.call("https://api.raindrop.io/rest/v1/user", {"Authorization": f"Bearer {secrets['token']}"}))


SERVICE = base.Service(
    name="raindrop",
    secrets=("token",),
    env={"RAINDROP_TOKEN": "token"},
    check=check,
    page="https://app.raindrop.io/settings/integrations",
)

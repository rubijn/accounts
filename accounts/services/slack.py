"""Slack: an incoming webhook, whose address is the secret."""
from . import base

HOST = "https://hooks.slack.com/"


def check(fields, secrets) -> base.Result:
    address = secrets["webhook_url"]
    if not address.startswith(HOST):
        return base.Result(base.REFUSED, "not a Slack webhook address")
    # A body without text sends no message: a live webhook answers 400, a revoked or unknown one
    # answers 403 or 404.
    response = base.call(address, body={})
    if response.code == 400:
        return base.Result(base.OK, can=("send",))
    return base.verdict(response, can=("send",), refusals=(403, 404, 410))


SERVICE = base.Service(
    name="slack",
    secrets=("webhook_url",),
    env={"SLACK_WEBHOOK_URL": "webhook_url"},
    check=check,
    page="https://api.slack.com/apps",
)

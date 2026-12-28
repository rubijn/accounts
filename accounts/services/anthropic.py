"""Anthropic: the Claude API, with an API key."""
from . import base


def check(fields, secrets) -> base.Result:
    # The list of models is a read-only call, at no cost.
    response = base.call("https://api.anthropic.com/v1/models?limit=1",
                         {"x-api-key": secrets["api_key"], "anthropic-version": "2023-06-01"})
    return base.verdict(response)


SERVICE = base.Service(
    name="anthropic",
    secrets=("api_key",),
    env={"ANTHROPIC_API_KEY": "api_key"},
    check=check,
    page="https://platform.claude.com/settings/keys",
)

"""Zernio: publication and statistics on social networks, with an API key."""
from . import base


def check(fields, secrets) -> base.Result:
    response = base.call("https://zernio.com/api/v1/accounts", {"Authorization": f"Bearer {secrets['api_key']}"})
    if response.code != 200:
        return base.verdict(response)
    networks = sorted({str(account.get("platform")) for account in response.json().get("accounts", []) if isinstance(account, dict)})
    return base.Result(base.OK, can=tuple(networks), detail="" if networks else "no network connected")


SERVICE = base.Service(
    name="zernio",
    secrets=("api_key",),
    env={"ZERNIO_API_KEY": "api_key"},
    check=check,
    page="https://zernio.com",
)

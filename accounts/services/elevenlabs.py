"""ElevenLabs: voices, sound effects and music, with an API key."""
from . import base


def check(fields, secrets) -> base.Result:
    response = base.call("https://api.elevenlabs.io/v1/user", {"xi-api-key": secrets["api_key"]})
    detail = response.json().get("detail")
    # A restricted key is valid, but may not be allowed to read the account.
    if response.code == 401 and isinstance(detail, dict) and detail.get("status") == "missing_permissions":
        return base.Result(base.OK, detail="restricted key: the account cannot be read")
    return base.verdict(response)


SERVICE = base.Service(
    name="elevenlabs",
    secrets=("api_key",),
    env={"ELEVENLABS_API_KEY": "api_key"},
    check=check,
    page="https://elevenlabs.io/app/settings/api-keys",
)

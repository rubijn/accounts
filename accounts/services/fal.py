"""fal.ai: image, video and sound models, with an API key."""
from . import base


def check(fields, secrets) -> base.Result:
    # Without a header this list is public; with an invalid key it answers 401.
    return base.verdict(base.call("https://api.fal.ai/v1/models?limit=1", {"Authorization": f"Key {secrets['api_key']}"}))


SERVICE = base.Service(
    name="fal",
    secrets=("api_key",),
    env={"FAL_KEY": "api_key"},
    check=check,
    page="https://fal.ai/dashboard/keys",
)

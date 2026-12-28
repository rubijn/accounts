"""The known services, one file each."""
from . import anthropic, bluesky, elevenlabs, fal, gmail, google, meta, slack, zernio
from .base import Service

SERVICES: dict[str, Service] = {
    module.SERVICE.name: module.SERVICE
    for module in (anthropic, bluesky, elevenlabs, fal, gmail, google, meta, slack, zernio)
}

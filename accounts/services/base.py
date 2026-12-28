"""What a service describes once: its secrets, its public fields, its variables, its check.

One file per service; each exposes `SERVICE`. A check is a read-only call: it publishes nothing,
spends nothing, and never puts a secret in a message.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from .. import __version__

AGENT = f"accounts/{__version__}"
TIMEOUT = 15  # seconds

OK, REFUSED, ERROR = "ok", "refused", "error"


@dataclass(frozen=True)
class Result:
    state: str  # OK, REFUSED, or ERROR when nothing can be concluded (outage, unexpected answer)
    detail: str = ""
    can: tuple[str, ...] = ()
    expires: str = ""


class Unreachable(Exception):
    """The service did not answer: this says nothing about the key."""


class NotObtained(Exception):
    """The service did not give the secret it was asked for. The message never quotes one."""


@dataclass(frozen=True)
class Response:
    code: int
    body: bytes

    def json(self) -> dict:
        try:
            data = json.loads(self.body)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}


def call(url: str, headers: Mapping[str, str] | None = None, body: dict | None = None,
         form: Mapping[str, str] | None = None) -> Response:
    """GET, or POST of a JSON body or of a form. An HTTP error is returned, not raised."""
    data, kind = None, {}
    if body is not None:
        data, kind = json.dumps(body).encode(), {"Content-Type": "application/json"}
    elif form is not None:
        data, kind = urllib.parse.urlencode(form).encode(), {"Content-Type": "application/x-www-form-urlencoded"}
    request = urllib.request.Request(
        url,
        data=data,
        headers={"User-Agent": AGENT, **kind, **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return Response(response.status, response.read())
    except urllib.error.HTTPError as error:
        return Response(error.code, error.read())
    except OSError as error:  # URLError, timeout, TLS: the address may be a secret, so it is not quoted
        raise Unreachable(type(getattr(error, "reason", error)).__name__) from None


def verdict(response: Response, can: tuple[str, ...] = (), refusals: tuple[int, ...] = (401, 403)) -> Result:
    """The common case: 2xx, the key works; 401 or 403, it is refused; the rest concludes nothing."""
    if 200 <= response.code < 300:
        return Result(OK, can=can)
    if response.code in refusals:
        return Result(REFUSED, f"key refused (response {response.code})")
    return Result(ERROR, f"response {response.code}")


@dataclass(frozen=True)
class Guide:
    """What `connect` says before it asks for the secrets of a service that is set up by hand."""
    steps: tuple[str, ...]  # one line per step
    followed: str  # date of the last time these steps were followed
    page: str = ""  # the console page to open
    ready: bool = True  # false: a step is left before the secrets can be typed


@dataclass(frozen=True)
class Service:
    name: str
    secrets: tuple[str, ...]  # names of the secrets of a connection, in the order they are typed
    env: Mapping[str, str]  # variable given by `run` -> name of a secret or of a public field
    fields: tuple[str, ...] = ()  # public fields allowed in the registry
    required: tuple[str, ...] = ()  # public fields that must be there
    lists: tuple[str, ...] = ()  # public fields whose value is a list of strings
    check: Callable[[Mapping[str, object], Mapping[str, str]], Result] | None = None  # (fields, secrets)
    page: str = ""  # where to create the key
    guide: Callable[[str, Mapping[str, object]], Guide] | None = None  # (name of the connection, fields)
    obtained: tuple[str, ...] = ()  # secrets that are not typed: `obtain` asks the service for them
    obtain: Callable[[Mapping[str, object], Mapping[str, str]], dict[str, str]] | None = None  # (fields, typed secrets)

    def __post_init__(self) -> None:
        assert not set(self.secrets) & set(self.fields), self.name
        assert set(self.env.values()) <= set(self.secrets) | set(self.fields), self.name
        assert set(self.required) | set(self.lists) <= set(self.fields), self.name
        assert set(self.obtained) <= set(self.secrets) and bool(self.obtained) == bool(self.obtain), self.name

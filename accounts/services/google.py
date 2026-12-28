"""Google: the key of a service account, a JSON file that Google lets a person download once.

It is not typed: a pasted key has several lines, and a terminal stops at the first one. `connect`
asks where the downloaded file is, and keeps its content on one line. The check signs a request for
an access token that opens nothing but the address of the account: Google accepts the key, or not.
What the account may read is decided in each product (Analytics, Search Console…), not here.
"""
from __future__ import annotations

import base64
import json
import shlex
import subprocess
import tempfile
import time
from pathlib import Path

from .. import prompt
from . import base

OPENSSL = "/usr/bin/openssl"
TOKEN = "https://oauth2.googleapis.com/token"  # never the address written in the file
SCOPE = "https://www.googleapis.com/auth/userinfo.email"
GRANT = "urn:ietf:params:oauth:grant-type:jwt-bearer"


def _account(text: str) -> dict | None:
    """The key file as an object, or None when it is not the key of a service account."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("type") != "service_account":
        return None
    email, key = data.get("client_email"), data.get("private_key")
    return data if isinstance(email, str) and email and isinstance(key, str) and "PRIVATE KEY" in key else None


def _signature(text: bytes, key: str) -> bytes | None:
    """RS256. The key goes through the standard input; only the text to sign, public, is in a file."""
    with tempfile.NamedTemporaryFile() as file:
        file.write(text)
        file.flush()
        try:
            done = subprocess.run([OPENSSL, "dgst", "-sha256", "-sign", "/dev/stdin", file.name], input=key.encode(),
                                  capture_output=True)
        except OSError:
            return None
    return done.stdout if done.returncode == 0 and done.stdout else None


def _encoded(part: bytes) -> bytes:
    return base64.urlsafe_b64encode(part).rstrip(b"=")


def check(fields, secrets) -> base.Result:
    account = _account(secrets["credentials"])
    if account is None:
        return base.Result(base.REFUSED, "not the key of a service account")
    now = int(time.time())
    claims = {"iss": account["client_email"], "scope": SCOPE, "aud": TOKEN, "iat": now, "exp": now + 600}
    request = b".".join(_encoded(json.dumps(part).encode()) for part in ({"alg": "RS256", "typ": "JWT"}, claims))
    signature = _signature(request, account["private_key"])
    if signature is None:
        return base.Result(base.ERROR, f"{OPENSSL} cannot sign with this key")
    response = base.call(TOKEN, form={"grant_type": GRANT, "assertion": (request + b"." + _encoded(signature)).decode()})
    answer = response.json()
    if response.code == 200 and (answer.get("access_token") or answer.get("id_token")):
        return base.Result(base.OK, f"key accepted for {account['client_email']}")
    if answer.get("error") in ("invalid_grant", "invalid_client", "disabled_client", "unauthorized_client"):
        return base.Result(base.REFUSED, "key deleted, account disabled, or wrong clock on this machine")
    return base.Result(base.ERROR, f"response {response.code} to the token request")


def obtain(fields, secrets) -> dict[str, str]:
    """The content of the downloaded file, on one line: the keychain takes no line break."""
    typed = prompt.field("path of the downloaded file (.json): ")
    try:
        path = " ".join(shlex.split(typed))  # a file dropped on the terminal comes quoted or escaped
    except ValueError:
        path = typed
    if not path:
        raise base.NotObtained("no file given")
    try:
        account = _account(Path(path).expanduser().read_text())
    except (OSError, UnicodeError, RuntimeError) as error:
        raise base.NotObtained(f"cannot read this file ({type(error).__name__})") from None
    if account is None:
        raise base.NotObtained("this file is not the key of a service account")
    return {"credentials": json.dumps(account, separators=(",", ":"))}


def guide(connection: str, fields) -> base.Guide:
    return base.Guide(followed="2026-12-24", page="https://console.cloud.google.com/iam-admin/serviceaccounts", steps=(
        "Choose the project and enable in it the interface of each product to read. Then choose the service account, or "
        "create one: it needs no role in the project.",
        "Its keys: add a key, type JSON. Google lets you download the file once.",
        "Give the address of the account a reading access in each product (Analytics, Search Console…). Their pages may "
        "answer that the address does not exist: their own interfaces for programs accept it.",
        "Type the path of the downloaded file when it is asked. Delete the file afterwards.",
    ))


SERVICE = base.Service(
    name="google",
    secrets=("credentials",),
    env={"GOOGLE_SERVICE_ACCOUNT": "credentials"},
    check=check,
    guide=guide,
    obtained=("credentials",),
    obtain=obtain,
)

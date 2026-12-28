"""YouTube: the OAuth client of a Google Cloud project, and the lasting token of one channel.

The token is not typed: Google gives it after a person agrees in the browser. The answer comes back
to this machine (loopback address, with a state and PKCE). The check asks for an access token of one
hour, then reads the channel. Nothing is sent to the channel, and no permission to change or delete
is asked.
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import secrets as random
import sys
import time
import urllib.parse
import webbrowser

from . import base

CONSENT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
CHANNELS = "https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true"
SCOPE = "https://www.googleapis.com/auth/"
PERMISSIONS = ("youtube.upload", "youtube.readonly", "yt-analytics.readonly")
CLIENT = ".apps.googleusercontent.com"
FOLLOWED = "2026-12-27"
WAIT = 300  # seconds for a person to agree


def _exchange(fields, secret: str, **form: str) -> base.Response:
    return base.call(TOKEN, form={"client_id": str(fields["client_id"]), "client_secret": secret, **form})


def _granted(answer: dict) -> set[str]:
    return {scope.removeprefix(SCOPE) for scope in str(answer.get("scope", "")).split()}


def _refusal(response: base.Response) -> base.Result:
    error = response.json().get("error")
    if error == "invalid_grant":
        return base.Result(base.REFUSED, "token expired or revoked")
    if error in ("invalid_client", "unauthorized_client"):
        return base.Result(base.REFUSED, "client_id or client_secret refused")
    return base.Result(base.ERROR, f"response {response.code} to the token request")


def check(fields, secrets) -> base.Result:
    response = _exchange(fields, secrets["client_secret"], grant_type="refresh_token", refresh_token=secrets["refresh_token"])
    answer = response.json()
    if response.code != 200 or not answer.get("access_token"):
        return _refusal(response)
    granted = _granted(answer)
    listed = base.call(CHANNELS, {"Authorization": f"Bearer {answer['access_token']}"})
    if listed.code != 200:
        return base.Result(base.ERROR, f"cannot read the channel (response {listed.code})")
    reached = {str(c.get("id")): str((c.get("snippet") or {}).get("title", ""))
               for c in listed.json().get("items") or [] if isinstance(c, dict)}
    if not reached:
        return base.Result(base.REFUSED, "this Google account has no YouTube channel")
    found = ", ".join(f"{title} ({name})" for name, title in reached.items())
    channel = fields.get("channel")
    if channel and channel not in reached:
        return base.Result(base.REFUSED, f"the token reaches another channel: {found}")
    can = (("publish",) if "youtube.upload" in granted else ()) + (("statistics",) if "yt-analytics.readonly" in granted else ())
    return base.Result(base.OK, "" if channel else f"channel {found}", can)


def _page(client: str, back: str, state: str, proof: str) -> str:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(proof.encode()).digest()).rstrip(b"=").decode()
    return CONSENT + "?" + urllib.parse.urlencode({
        "client_id": client, "redirect_uri": back, "response_type": "code", "scope": " ".join(SCOPE + p for p in PERMISSIONS),
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
        "access_type": "offline", "prompt": "consent select_account"})


def _agreement(client: str) -> tuple[str, str, str]:
    """Open the page of Google and wait for its answer. Gives the code, the proof (PKCE) and the return address."""
    proof, state, received = random.token_urlsafe(64), random.token_urlsafe(24), {}

    class Return(http.server.BaseHTTPRequestHandler):
        timeout = 10  # a browser may open a connection and send nothing

        def do_GET(self) -> None:
            query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            ours = random.compare_digest(query.get("state", "").encode(), state.encode())
            if ours:
                received.update(query)
            self.send_response(200 if ours else 404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Done, you can close this tab." if ours and "code" in query else b"No agreement received.")

        def log_message(self, *_) -> None:  # the address holds the code: never written
            pass

    with http.server.HTTPServer(("127.0.0.1", 0), Return) as server:
        back = f"http://127.0.0.1:{server.server_port}"
        page = _page(client, back, state, proof)
        print("Google opens in the browser: choose the account of the channel and tick every permission. "
              f"Waiting {WAIT // 60} minutes.\nIf it opened in the wrong window, paste this address in the right one:\n{page}",
              file=sys.stderr, flush=True)
        try:
            webbrowser.open(page)
        except (webbrowser.Error, OSError):
            pass
        end = time.monotonic() + WAIT
        while not received and (left := end - time.monotonic()) > 0:  # a browser may ask for something else first
            server.timeout = left
            server.handle_request()
    if "code" not in received:
        raise base.NotObtained(f"Google gave no agreement ({'refused' if 'error' in received else 'nothing received'})")
    return received["code"], proof, back


def obtain(fields, secrets) -> dict[str, str]:
    """The lasting token, once a person has agreed in the browser."""
    code, proof, back = _agreement(str(fields["client_id"]))
    response = _exchange(fields, secrets["client_secret"], grant_type="authorization_code", code=code, code_verifier=proof,
                         redirect_uri=back)
    answer = response.json()
    if response.code != 200:
        raise base.NotObtained(_refusal(response).detail)
    absent = [p for p in PERMISSIONS if p not in _granted(answer)]
    if absent:
        raise base.NotObtained(f"permissions not ticked: {', '.join(absent)}")
    if not answer.get("refresh_token"):
        raise base.NotObtained("Google gave no lasting token")
    if answer.get("refresh_token_expires_in"):  # what Google says when the project is in testing mode
        raise base.NotObtained("this token would expire after a few days: the Google project is in testing mode, put it in personal mode")
    return {"refresh_token": answer["refresh_token"]}


def guide(connection: str, fields) -> base.Guide:
    if not str(fields.get("client_id", "")).endswith(CLIENT):
        return base.Guide(ready=False, followed=FOLLOWED, page="https://console.cloud.google.com/auth/overview/personal", steps=(
            "Sign in with the Google account that owns the channel, and create a project for it.",
            "Put the project in personal mode, on the page above: in testing mode the token expires after 7 days, and "
            "publishing an external app asks for a website of your own.",
            "Enable two interfaces: YouTube Data API v3 and YouTube Analytics API.",
            "Create an OAuth client of the type Desktop app.",
            f"Keep its client ID at hand: it ends with {CLIENT}, and it is public.",
        ))
    return base.Guide(followed=FOLLOWED, page="https://console.cloud.google.com/auth/clients", steps=(
        "Client secret: on the page of the client, or in the file Google lets you download. Paste it when it is asked.",
        "Then Google opens in the browser: choose the account of the channel, and tick the three permissions (send a "
        "video, read the channel, read its statistics). Nothing allows to change or delete a video.",
        "Delete the downloaded file afterwards.",
    ))


SERVICE = base.Service(
    name="youtube",
    secrets=("client_secret", "refresh_token"),
    fields=("client_id", "channel"),
    required=("client_id",),
    env={"YOUTUBE_CLIENT_ID": "client_id", "YOUTUBE_CLIENT_SECRET": "client_secret", "YOUTUBE_REFRESH_TOKEN": "refresh_token"},
    check=check,
    guide=guide,
    obtained=("refresh_token",),
    obtain=obtain,
)

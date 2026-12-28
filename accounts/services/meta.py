"""Meta: an app, its secret, and the token that publishes on Instagram.

For apps with the unified login: the calls go to graph.facebook.com. The check inspects the token
with the app token (`app_id|app_secret`), which proves both secrets at once, then reads the
Instagram accounts the token reaches. Nothing is published.

Measured on 2026-12-27: a token cannot inspect itself (response 400); a wrong app secret gives 401,
code 190; a wrong token gives 200 with `is_valid` false.
"""
from __future__ import annotations

import urllib.parse
from datetime import datetime, timezone

from . import base

GRAPH = "https://graph.facebook.com/v27.0/"
CONSOLE = "https://developers.facebook.com/apps/"
PUBLISH = ("instagram_basic", "instagram_content_publish")
STATISTICS = "instagram_manage_insights"
ALWAYS_GIVEN = {"public_profile"}  # given to every token, never to declare
FOLLOWED = "2026-12-26"
REASONS = {458: "the app was removed by the user", 460: "the password changed", 463: "expired"}  # subcodes of code 190


def _day(instant: int) -> str:
    return datetime.fromtimestamp(instant, tz=timezone.utc).date().isoformat()


def check(fields, secrets) -> base.Result:
    app = str(fields.get("app_id", ""))
    if not app.isdigit():
        return base.Result(base.ERROR, "app_id is not declared in the registry: the token cannot be inspected")
    token = secrets["token"]
    response = base.call(GRAPH + "debug_token?" + urllib.parse.urlencode({"input_token": token}),
                         {"Authorization": f"Bearer {app}|{secrets['app_secret']}"})
    if response.code != 200:
        if response.json().get("error", {}).get("code") == 190:
            return base.Result(base.REFUSED, "app_id or app_secret refused")
        return base.Result(base.ERROR, f"response {response.code}")
    data = response.json().get("data")
    if not isinstance(data, dict) or "is_valid" not in data:
        return base.Result(base.ERROR, "unexpected answer to the token inspection")
    if not data["is_valid"]:
        error = data.get("error") if isinstance(data.get("error"), dict) else {}
        return base.Result(base.REFUSED, f"token refused: {REASONS.get(error.get('subcode'), 'not valid')}")
    if str(data.get("app_id")) != app:
        return base.Result(base.REFUSED, "the token belongs to another app")

    granted = {str(permission) for permission in data.get("scopes") or []}
    declared = [str(permission) for permission in fields.get("permissions", [])]
    absent = [permission for permission in declared if permission not in granted]
    if absent:
        return base.Result(base.REFUSED, f"the token lacks: {', '.join(absent)}; a permission is added with a new token")
    ends = [instant for instant in (data.get("expires_at"), data.get("data_access_expires_at"))
            if isinstance(instant, int) and instant > 0]
    expires = _day(min(ends)) if ends else "never"

    account = fields.get("instagram")
    if account:
        listed = base.call(GRAPH + "me/assigned_instagram_accounts?fields=username", {"Authorization": f"Bearer {token}"})
        if listed.code != 200:
            return base.Result(base.ERROR, f"cannot list the Instagram accounts of the token (response {listed.code})", expires=expires)
        reached = sorted({str(a["username"]) for a in listed.json().get("data", []) if isinstance(a, dict) and a.get("username")})
        if account not in reached:
            which = f"it reaches: {', '.join(reached)}" if reached else "it reaches no Instagram account"
            return base.Result(base.REFUSED, f"the token does not reach the Instagram account {account}; {which}", expires=expires)

    can = (("publish",) if granted.issuperset(PUBLISH) else ()) + (("statistics",) if STATISTICS in granted else ())
    extra = sorted(granted - set(declared) - ALWAYS_GIVEN) if declared else []
    detail = f"also granted: {', '.join(extra)}" if extra else "" if can else "no Instagram permission"
    return base.Result(base.OK, detail, can, expires)


def guide(connection: str, fields) -> base.Guide:
    app = str(fields.get("app_id", ""))
    account = str(fields.get("instagram") or "")
    if not app.isdigit():
        return base.Guide(ready=False, followed=FOLLOWED, page=CONSOLE, steps=(
            "Sign in with the Facebook account that owns your apps: a Meta developer account needs one.",
            "Create an app for this project only. Meta asks for a business portfolio: create one for the project. "
            "No Facebook page is needed.",
            "Add only the use case for Instagram: an extra use case can bring permissions the project does not need. "
            "New apps get the unified login: their calls go to graph.facebook.com.",
            f"The Instagram account{f' {account}' if account else ''} must be a professional account. Add it to the app "
            "as an Instagram tester, then accept the invitation from that account.",
            "Keep the app ID at hand: it is a number, and it is public.",
        ))
    permissions = ", ".join(str(permission) for permission in fields.get("permissions", [])) or \
        f"{', '.join(PUBLISH)} to publish, {STATISTICS} for the statistics"
    return base.Guide(followed=FOLLOWED, page=f"{CONSOLE}{app}/", steps=(
        "App secret: in the basic settings of the app. It is asked first.",
        f"Token: generate it in the dashboard of the app, for {account or 'the Instagram account of the project'}, "
        f"with these permissions: {permissions}.",
        "A permission forgotten now means a new token later.",
        "Paste each value when it is asked. Nothing is shown; Meta inspects the token before anything is stored.",
    ))


SERVICE = base.Service(
    name="meta",
    secrets=("app_secret", "token"),
    fields=("app_id", "instagram", "permissions"),
    lists=("permissions",),
    env={"META_ACCESS_TOKEN": "token", "META_APP_SECRET": "app_secret"},
    check=check,
    guide=guide,
)

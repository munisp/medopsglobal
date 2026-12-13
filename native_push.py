"""Deliver a fixed alert only. APNs signing and FCM workload identity stay on workers."""

import os, time, re, functools, threading
from pathlib import Path
import jwt, httpx, requests
from common import require

TITLE = "MedOps Global"
BODY = "Your workspace needs review."
lock = threading.Lock()


def validate(p):
    provider = p["provider"]
    token = p["token"]
    require(provider in ("apns", "fcm") and isinstance(token, str))
    require(
        re.fullmatch(
            r"[A-Fa-f0-9]{64}" if provider == "apns" else r"[a-zA-Z0-9_:.\-]{32,4096}",
            token,
        )
    )
    return dict(provider=provider, token=token)


@functools.lru_cache(2)
def apple_token(bucket, team, kid, path):
    return jwt.encode(
        {"iss": team, "iat": bucket * 1200},
        Path(path).read_bytes(),
        algorithm="ES256",
        headers={"kid": kid},
    )


@functools.lru_cache(1)
def google_identity():
    import google.auth

    return google.auth.default(
        scopes=["https://www.googleapis.com/auth/firebase.messaging"]
    )[0]


def google_token():
    from google.auth.transport.requests import Request

    with lock:
        credentials = google_identity()
        if not credentials.valid:
            credentials.refresh(Request())
        return credentials.token


def configured(provider):
    return all(
        os.getenv(k)
        for k in (
            ("APNS_TEAM", "APNS_KEY_ID", "APNS_KEY_FILE", "APNS_TOPIC")
            if provider == "apns"
            else ("FCM_PROJECT",)
        )
    )


def deliver(p):
    item = validate(p)
    token = item["token"]
    if item["provider"] == "apns":
        host = {
            "production": "api.push.apple.com",
            "sandbox": "api.sandbox.push.apple.com",
        }[os.environ["APNS_ENVIRONMENT"]]
        bearer = apple_token(
            int(time.time()) // 1200,
            os.environ["APNS_TEAM"],
            os.environ["APNS_KEY_ID"],
            os.environ["APNS_KEY_FILE"],
        )
        with httpx.Client(
            http2=True, timeout=5, follow_redirects=False, trust_env=False
        ) as client:
            res = client.post(
                "https://" + host + "/3/device/" + token,
                headers={
                    "authorization": "bearer " + bearer,
                    "apns-topic": os.environ["APNS_TOPIC"],
                    "apns-push-type": "alert",
                    "apns-expiration": str(int(time.time()) + 300),
                    "apns-collapse-id": "workspace",
                },
                json={"aps": {"alert": {"title": TITLE, "body": BODY}}},
            )
            if res.status_code == 410:
                return 410
            if res.status_code == 400 and res.json().get("reason") == "BadDeviceToken":
                return 410
            return 503 if res.status_code == 404 else res.status_code
    project = os.environ["FCM_PROJECT"]
    require(re.fullmatch("[a-z][a-z0-9-]{4,29}", project))
    res = requests.post(
        f"https://fcm.googleapis.com/v1/projects/{project}/messages:send",
        headers={"Authorization": "Bearer " + google_token()},
        json={
            "message": {
                "token": token,
                "notification": {"title": TITLE, "body": BODY},
                "android": {
                    "ttl": "300s",
                    "collapse_key": "workspace",
                    "notification": {"channel_id": "operations"},
                },
            }
        },
        timeout=5,
        allow_redirects=False,
    )
    if res.status_code == 404:
        details = res.json().get("error", {}).get("details", [])
        return (
            410 if any(d.get("errorCode") == "UNREGISTERED" for d in details) else 503
        )
    return res.status_code

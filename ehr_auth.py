"""Server credentials supplied by the tenant deployment. Never forward on redirects."""

import os, time, uuid, json, base64, re
from urllib.parse import urlsplit, quote_plus
import requests, jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from common import require


def secure(url):
    u = urlsplit(url)
    return (
        u.scheme == "https"
        and u.hostname
        and not (
            u.username
            or u.password
            or u.fragment
            or u.query
            or "\\" in url
            or any(c.isspace() for c in url)
        )
    )


def policy(p):
    e = os.environ
    mode = e.get(p + "AUTH", "bearer")
    if mode == "bearer":
        require(
            e.get(p + "TOKEN")
            and not e.get(p + "RELEASE")
            and not e.get(p + "ENV")
            and not e.get("EHR_APPROVER_KEY")
        )
        return mode
    require(mode in ("basic", "private_key_jwt") and not e.get(p + "TOKEN"))
    fields = (["GROUP"] if p == "FHIR_MODMED_" else []) + [
        "URL",
        "TOKEN_URL",
        "CLIENT_ID",
        "SCOPES",
        "AUTH",
        "ENV",
    ]
    if mode == "private_key_jwt":
        fields += ["KEY_ID", "ALG"]
    else:
        require(e[p + "CLIENT_SECRET"])
    config = {k: e[p + k] for k in fields}
    require(
        all(config.values()) and secure(config["URL"]) and secure(config["TOKEN_URL"])
    )
    require(
        config["ENV"] in ("test", "production")
        and config.get("ALG", "RS384") in ("RS384", "RS256")
    )
    if mode == "private_key_jwt":
        require(e[p + "PRIVATE_KEY"])
    release = json.loads(e[p + "RELEASE"])
    decode = lambda v: base64.b64decode(v, validate=True)
    raw = decode(release["payload"])
    Ed25519PublicKey.from_public_bytes(decode(e["EHR_APPROVER_KEY"])).verify(
        decode(release["signature"]), raw
    )
    doc = json.loads(raw)
    require(
        doc["tenant"] == e["FHIR_TENANT"]
        and doc["prefix"] == p
        and doc["config"] == config
    )
    require(doc["start"] <= time.time() < doc["expires"] <= doc["start"] + 90 * 86400)
    for key in ["vendor", "customer"] + (
        ["uat"] if config["ENV"] == "production" else []
    ):
        require(re.fullmatch(r"[A-Za-z0-9_.-]{3,100}", doc[key]))
    return mode


def configured(p):
    try:
        policy(p)
        return True
    except Exception:
        return False


def token(p):
    try:
        mode = policy(p)
        get = lambda key: os.environ[p + key]
        if mode == "bearer":
            return get("TOKEN")
        url = get("TOKEN_URL")
        client = get("CLIENT_ID")
        body = dict(grant_type="client_credentials", scope=get("SCOPES"))
        auth = None
        if mode == "basic":
            auth = (quote_plus(client), quote_plus(get("CLIENT_SECRET")))
        else:
            now = int(time.time())
            body.update(
                client_assertion_type="urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                client_assertion=jwt.encode(
                    dict(
                        iss=client,
                        sub=client,
                        aud=url,
                        jti=str(uuid.uuid4()),
                        iat=now,
                        exp=now + 180,
                    ),
                    get("PRIVATE_KEY"),
                    algorithm=get("ALG"),
                    headers={"kid": get("KEY_ID")},
                ),
            )
        with requests.post(
            url,
            data=body,
            auth=auth,
            timeout=(4, 12),
            allow_redirects=False,
            stream=True,
        ) as r:
            require(r.status_code == 200)
            data = json.loads(r.raw.read(65537, decode_content=True))
            require(
                data["token_type"].lower() == "bearer"
                and int(data.get("expires_in", 180)) > 10
            )
            require(
                set(data.get("scope", body["scope"]).split())
                == set(body["scope"].split())
            )
            require(re.fullmatch(r"[a-zA-Z0-9._~+/-]+=*", data["access_token"]))
            return data["access_token"]
    except Exception:
        raise ValueError("EHR authorization unavailable") from None

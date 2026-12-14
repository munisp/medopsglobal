"""Bounded FHIR R4 transport for Medplum and a configured source EHR."""

import json, re, time, uuid
from urllib.parse import urlsplit, urlencode
from pathlib import Path
import jwt, requests
from common import require


class Retry(Exception):
    """Delivery is uncertain. Reconcile identifiers before any retry."""


def rid(x):
    require(
        isinstance(x, str)
        and re.fullmatch(r"[A-Za-z0-9.-]{1,64}", x)
        and x not in (".", "..")
    )
    return x


def endpoint(value, local):
    p = urlsplit(value)
    require(p.hostname and not (p.query or p.fragment or p.username or p.password))
    require(
        p.scheme == "https"
        or (local and p.scheme == "http" and p.hostname == "127.0.0.1")
    )
    return value.rstrip("/")


def json_request(method, url, **kwargs):
    try:
        with requests.request(
            method, url, timeout=(4, 20), allow_redirects=False, stream=True, **kwargs
        ) as res:
            if res.status_code in (408, 429) or res.status_code >= 500:
                raise Retry()
            require(res.status_code in (200, 201))
            content = bytearray()
            for part in res.iter_content(32768):
                content.extend(part)
                require(len(content) <= 4_000_000)
            data = json.loads(content)
            require(
                type(data) is dict and data.get("resourceType") != "OperationOutcome"
            )
            return data
    except requests.RequestException as exc:
        raise Retry() from exc


class Client:
    def __init__(
        self,
        base,
        token_url,
        client,
        secret=None,
        *,
        local=False,
        scope="",
        private_key=None,
        kid=None,
    ):
        self.local = local
        self.base = endpoint(base, local)
        self.token_url = endpoint(token_url, local)
        require(bool(secret) != bool(private_key) and client)
        self.client, self.secret, self.private_key, self.kid, self.scope = (
            client,
            secret,
            private_key,
            kid,
            scope,
        )
        self.expires = 0

    def headers(self):
        if time.monotonic() >= self.expires:
            body = dict(grant_type="client_credentials")
            if self.scope:
                body["scope"] = self.scope
            if self.private_key:
                require(self.kid and self.scope)
                body["client_assertion_type"] = (
                    "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
                )
                body["client_assertion"] = jwt.encode(
                    dict(
                        iss=self.client,
                        sub=self.client,
                        aud=self.token_url,
                        exp=int(time.time()) + 240,
                        jti=str(uuid.uuid4()),
                    ),
                    Path(self.private_key).read_bytes(),
                    algorithm="RS384",
                    headers={"kid": self.kid},
                )
            else:
                body.update(client_id=self.client, client_secret=self.secret)
            token = json_request("POST", self.token_url, data=body)
            require(
                token.get("token_type", "Bearer").lower() == "bearer"
                and token["access_token"]
            )
            self.access = token["access_token"]
            self.expires = time.monotonic() + max(
                0, min(600, int(token.get("expires_in", 300))) - 30
            )
        return {
            "Authorization": "Bearer " + self.access,
            "Accept": "application/fhir+json",
        }

    def call(self, method, path="", body=None, headers=None, params=None):
        hdr = self.headers()
        if body is not None:
            hdr["Content-Type"] = "application/fhir+json"
        return json_request(
            method,
            self.base + "/" + path,
            headers={**hdr, **(headers or {})},
            json=body,
            params=params,
        )

    def project(self):
        require(self.base.endswith("/fhir/R4"))
        result = json_request(
            "GET", self.base[:-8] + "/auth/me", headers=self.headers()
        )
        require(
            self.local
            or (
                not result["project"].get("superAdmin")
                and not result["membership"].get("admin")
            )
        )
        return rid(result["project"]["id"])

    def capabilities(self):
        x = self.call("GET", "metadata")
        require(
            x["resourceType"] == "CapabilityStatement"
            and x["fhirVersion"].startswith("4.0.")
            and x["status"] == "active"
        )
        return {
            r["type"]: {i["code"] for i in r.get("interaction", [])}
            for rest in x["rest"]
            if rest["mode"] == "server"
            for r in rest["resource"]
        }

    def read(self, kind, key):
        x = self.call("GET", rid(kind) + "/" + rid(key))
        require(x["resourceType"] == kind and x["id"] == key)
        return x

    def lookup(self, kind, identifier):
        pair = identifier["system"] + "|" + identifier["value"]
        b = self.call("GET", rid(kind), params={"identifier": pair, "_count": 2})
        require(b["resourceType"] == "Bundle" and b["type"] == "searchset")
        rows = b.get("entry", [])
        require(
            len(rows) <= 1
            and b.get("total", 0) <= 1
            and not any(link["relation"] == "next" for link in b.get("link", []))
        )
        if not rows:
            return None
        r = rows[0]["resource"]
        require(r["resourceType"] == kind and identifier in r["identifier"])
        rid(r["id"])
        return r

    def create_once(self, value, identity, check_grant=lambda: None):
        kind = value["resourceType"]
        found = self.lookup(kind, identity)
        if found:
            return found
        condition = urlencode(
            dict(identifier=identity["system"] + "|" + identity["value"])
        )
        check_grant()
        result = self.call(
            "POST", rid(kind), value, headers={"If-None-Exist": condition}
        )
        require(result["resourceType"] == kind)
        return self.read(kind, result["id"])

    def transaction(self, entries):
        require(0 < len(entries) <= 50)
        b = self.call(
            "POST", body=dict(resourceType="Bundle", type="transaction", entry=entries)
        )
        require(
            b["resourceType"] == "Bundle"
            and b["type"] == "transaction-response"
            and len(b["entry"]) == len(entries)
        )
        require(
            all(
                str(e["response"]["status"]).split()[0] in ("200", "201")
                for e in b["entry"]
            )
        )
        return b

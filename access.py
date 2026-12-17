"""Server-side login sessions. Access tokens never enter browser storage."""

import os, uuid, time
from flask import session, request, abort, redirect
from authlib.integrations.flask_client import OAuth
import domain as d
import token_crypto


def init(q):
    q(
        "CREATE TABLE IF NOT EXISTS logins (sid TEXT PRIMARY KEY, token TEXT NOT NULL, expires BIGINT)"
    )


def install(app, db, issuer, client_id=d.slug):
    if not issuer:
        return
    origin = os.environ["PUBLIC_URL"].rstrip("/")
    app.config.update(
        SECRET_KEY=os.environ["COOKIE_KEY"],
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_NAME=client_id + "-session",
    )
    oauth = OAuth(app)
    oidc = oauth.register(
        "realm",
        client_id=client_id,
        client_secret=os.environ["OIDC_SECRET"],
        server_metadata_url=issuer + "/.well-known/openid-configuration",
        client_kwargs={"scope": "openid profile", "code_challenge_method": "S256"},
    )

    @app.before_request
    def origin_check():
        if (
            request.method == "POST"
            and request.path != "/events/stripe"
            and not request.headers.get("Authorization")
            and request.headers.get("Origin") != origin
        ):
            abort(403)

    @app.get("/login")
    def login():
        destination = request.args.get("portal")
        session["destination"] = (
            "/portal.html?role=" + destination
            if client_id == d.slug and destination in ("patient", "provider", "payer")
            else "/"
        )
        return oidc.authorize_redirect(origin + "/callback")

    @app.get("/callback")
    def callback():
        t = oidc.authorize_access_token()
        destination = session.get("destination", "/")
        session.clear()
        session["sid"] = uuid.uuid4().hex
        with db() as q:
            q("DELETE FROM logins WHERE expires<=?", (int(time.time()),))
            q(
                "INSERT INTO logins VALUES(?,?,?)",
                (
                    session["sid"],
                    token_crypto.encrypt(t["access_token"]),
                    int(time.time()) + min(3600, t["expires_in"]),
                ),
            )
        return redirect(destination)

    @app.post("/logout")
    def logout():
        with db() as q:
            q("DELETE FROM logins WHERE sid=?", (session.get("sid", ""),))
        session.clear()
        return "", 204


def token(db):
    if request.headers.get("Authorization", "").startswith("Bearer "):
        return request.headers["Authorization"][7:]
    with db() as q:
        row = q(
            "SELECT token FROM logins WHERE sid=? AND expires>?",
            (session.get("sid", ""), int(time.time())),
        ).fetchone()
        if row and not row[0].startswith(token_crypto.PREFIX + ":"):
            encrypted = token_crypto.encrypt(row[0])
            q(
                "UPDATE logins SET token=? WHERE sid=? AND token=?",
                (encrypted, session.get("sid", ""), row[0]),
            )
    if not row:
        abort(401)
    return token_crypto.decrypt(row[0])

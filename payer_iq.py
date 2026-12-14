"""Independent MedOps IQ payer service. No provider API or claims worker."""

import datetime as dt
from contextlib import contextmanager
import json, os, re, sqlite3
from pathlib import Path
import jwt
from flask import Flask, abort, jsonify, request, send_from_directory
import access, payer_study as study, payer_protocol
from common import require

CLIENT = "medops-iq"
ROLES = set(study.ROLES.values()) | set(study.READERS)


def create_app(*, demo_db=None, clock=lambda: dt.datetime.now(dt.timezone.utc).date()):
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 1400000
    demo = demo_db is not None
    if demo:
        require(os.getenv("MODE", "demo") == "demo" and not os.getenv("OIDC_ISSUER"))
        tenant = "training"
    else:
        issuer = os.environ["OIDC_ISSUER"]
        tenant = os.environ["IQ_TENANT"]
        dsn = os.environ["DATABASE_URL"]
        until = dt.date.fromisoformat(os.environ["IQ_CONTRACT_END"])
        require(
            issuer.startswith("https://")
            and os.environ["PUBLIC_URL"].startswith("https://")
            and tenant
            and dsn
            and len(os.environ["COOKIE_KEY"]) >= 32
        )
        require(
            re.fullmatch(r".+@sha256:[a-f0-9]{64}", os.environ["IMAGE"])
            and os.environ["MEDOPS_IQ_AUTHORITY"]
        )
        jwks = jwt.PyJWKClient(issuer + "/protocol/openid-connect/certs")

    @contextmanager
    def db():
        if demo:
            conn = sqlite3.connect(demo_db, timeout=8)
            conn.execute("BEGIN IMMEDIATE")
        else:
            import psycopg

            conn = psycopg.connect(dsn)
        try:
            yield lambda sql, args=(): conn.execute(
                sql if demo else sql.replace("?", "%s"), args
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    with db() as q:
        if not demo:
            q("SELECT pg_advisory_xact_lock(987151)")
        access.init(q)
        q(
            "CREATE TABLE IF NOT EXISTS iq_studies(tenant TEXT,id TEXT,rev INTEGER,body TEXT,PRIMARY KEY(tenant,id))"
        )
        q(
            "CREATE TABLE IF NOT EXISTS iq_roles(tenant TEXT,actor TEXT,role TEXT,PRIMARY KEY(tenant,actor))"
        )
        q(
            "CREATE TABLE IF NOT EXISTS iq_trail(tenant TEXT,id TEXT,rev INTEGER,event TEXT,PRIMARY KEY(tenant,id,rev))"
        )
    if not demo:
        access.install(app, db, issuer, CLIENT)

    @app.before_request
    def local():
        if demo and (
            request.host.split(":")[0] not in ("localhost", "127.0.0.1")
            or request.headers.get("Sec-Fetch-Site") == "cross-site"
        ):
            abort(403)

    @app.after_request
    def protect(response):
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            }
        )
        return response

    def identity():
        if demo:
            role = request.headers.get("X-Demo-Role", "sponsor")
            if role not in ROLES:
                abort(403)
            return "demo-" + role, role
        if clock() > until:
            abort(403)
        token = access.token(db)
        try:
            claims = jwt.decode(
                token,
                jwks.get_signing_key_from_jwt(token).key,
                algorithms=["RS256"],
                issuer=issuer,
                audience=CLIENT,
                options={"require": ["exp", "sub", "tenant"]},
            )
            roles = set(claims["resource_access"][CLIENT]["roles"]) & ROLES
            if claims["tenant"] != tenant or len(roles) != 1 or not claims["sub"]:
                abort(403)
            return claims["sub"], roles.pop()
        except (jwt.PyJWTError, KeyError, ValueError, TypeError):
            abort(401)

    @app.get("/ready")
    def ready():
        with db() as q:
            q("SELECT 1")
        return {"ok": True}

    @app.get("/")
    def home():
        return send_from_directory("web", "payer.html")

    @app.get("/<name>")
    def static_file(name):
        if name not in ("payer.css", "payer.js"):
            abort(404)
        return send_from_directory("web", name)

    def visible(s, role, actor, t):
        if not demo and s["phase"] != "Stopped":
            try:
                payer_protocol.verify(s["scope"], s["authorization"], t)
            except (ValueError, TypeError, KeyError):
                s["phase"] = "Authorization hold"
        return study.view(s, role, actor, t)

    @app.route("/studies", methods=["GET", "POST"])
    def studies():
        actor, role = identity()
        t = clock()
        try:
            with db() as q:
                q(
                    "INSERT INTO iq_roles VALUES(?,?,?) ON CONFLICT DO NOTHING",
                    (tenant, actor, role),
                )
                if (
                    q(
                        "SELECT role FROM iq_roles WHERE tenant=? AND actor=?",
                        (tenant, actor),
                    ).fetchone()[0]
                    != role
                ):
                    abort(403)
                if request.method == "GET":
                    page = int(request.args.get("page", "0"))
                    require(0 <= page <= 100000)
                    rows = q(
                        "SELECT body FROM iq_studies WHERE tenant=? ORDER BY id LIMIT 11 OFFSET ?",
                        (tenant, page * 10),
                    ).fetchall()
                    return jsonify(
                        tenant=tenant,
                        role=role,
                        demo=demo,
                        more=len(rows) > 10,
                        studies=[
                            visible(json.loads(r[0]), role, actor, t) for r in rows[:10]
                        ],
                    )
                if not request.is_json:
                    abort(400)
                p = request.get_json()
                require(type(p) == dict)
                if p["action"] == "open":
                    if demo:
                        p = dict(
                            action="open",
                            cohort=json.loads(
                                Path(
                                    app.root_path, "web/review-examples.json"
                                ).read_text()
                            )["plan_load"],
                            target="DEMO-Q",
                            product="Quality",
                            protocol="training",
                        )
                    current = None
                    old = 0
                else:
                    require(type(p["id"]) == str and type(p["revision"]) == int)
                    row = q(
                        "SELECT body,rev FROM iq_studies WHERE tenant=? AND id=?",
                        (tenant, p["id"]),
                    ).fetchone()
                    if not row:
                        abort(404)
                    if row[1] != p["revision"]:
                        abort(409)
                    current, old = json.loads(row[0]), row[1]
                if not demo and current is not None and p["action"] != "stop":
                    payer_protocol.verify(current["scope"], current["authorization"], t)
                s = study.change(current, p, actor, role, t, tenant, demo)
                if not demo and not old:
                    payer_protocol.verify(s["scope"], p["authorization"], t)
                    s["authorization"] = p["authorization"]
                values = (old + 1, json.dumps(s, allow_nan=False), tenant, s["id"])
                cursor = (
                    q(
                        "UPDATE iq_studies SET rev=?,body=? WHERE tenant=? AND id=? AND rev=?",
                        (*values, old),
                    )
                    if old
                    else q(
                        "INSERT INTO iq_studies(rev,body,tenant,id) VALUES(?,?,?,?) ON CONFLICT DO NOTHING",
                        values,
                    )
                )
                if cursor.rowcount != 1:
                    abort(409)
                q(
                    "INSERT INTO iq_trail VALUES(?,?,?,?)",
                    (tenant, s["id"], old + 1, json.dumps(s["audit"][-1])),
                )
                return jsonify(study.view(s, role, actor, t))
        except (
            KeyError,
            ValueError,
            TypeError,
            AttributeError,
            IndexError,
            OverflowError,
            RecursionError,
        ):
            abort(422)

    return app


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as root:
        create_app(demo_db=root + "/demo.db").run(host="127.0.0.1", port=8120)

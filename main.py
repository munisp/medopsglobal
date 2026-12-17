import os, sqlite3, json, uuid, time, subprocess, datetime as dt
from pathlib import Path
from werkzeug.exceptions import Forbidden
from contextlib import contextmanager
from flask import Flask, request, jsonify, send_from_directory, abort
import pop_review, command_center, simulation_lab, revenue_api, medplum_sync
import health_ops, ehr_network, review_examples
import regulatory, pathways, iq_operations, iq_bridge, certification, chart_intelligence, population, outreach
import domain as d
import suite, assurance, clinical_links, autonomy
import exchange, edi_inbox
import ops, integrations, stream, payer, hashlib
import experience, notifications, decision_support, readiness_ai
import access, billing, agents, specialist, requests
import audit, schema, observability, healthcheck, retention

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 3000000
dsn = os.getenv("DATABASE_URL")
issuer = os.getenv("OIDC_ISSUER")
if issuer:
    import jwt

    jwks = jwt.PyJWKClient(issuer + "/protocol/openid-connect/certs")
if os.getenv("MODE", "demo") != "demo" and not (issuer and dsn):
    raise RuntimeError("Set OIDC_ISSUER and DATABASE_URL")


@contextmanager
def db():
    if dsn:
        import psycopg

        c = psycopg.connect(dsn)
    else:
        c = sqlite3.connect(os.getenv("DB", "local.db"), timeout=10)
        c.execute("BEGIN IMMEDIATE")
    try:
        yield lambda q, p=(): c.execute(q.replace("?", "%s") if dsn else q, p)
        c.commit()
    except:
        c.rollback()
        raise
    finally:
        c.close()


with db() as q:
    if dsn:
        q("SELECT pg_advisory_xact_lock(487701)")
    access.init(q)
    ops.init(q)
    billing.init(q)
    agents.init(q)
    q(
        "CREATE TABLE IF NOT EXISTS spaces (tenant TEXT PRIMARY KEY, rev INTEGER, body TEXT)"
    )
    q(
        "CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, tenant TEXT, rev INTEGER, body TEXT, sent INTEGER DEFAULT 0)"
    )
    q(
        "CREATE TABLE IF NOT EXISTS command_keys(tenant TEXT,token TEXT,fingerprint TEXT,rev BIGINT,PRIMARY KEY(tenant,token))"
    )
    integrations.init(q)
    stream.init(q)
    experience.init(q)
    command_center.init(q)
    simulation_lab.init(q)
    revenue_api.init(q)
    medplum_sync.init(q)
    q(
        "CREATE TABLE IF NOT EXISTS advice_log(tenant TEXT, actor TEXT, claim TEXT, rev BIGINT, day TEXT, result TEXT)"
    )
    exchange.init(q)
    if os.getenv("MIGRATION_MODE", "upgrade") == "verify":
        if not schema.current(q):
            raise RuntimeError("Database schema is not at the required version")
    else:
        schema.backfill(q)


@app.before_request
def local_demo():
    if not issuer and (
        request.host.split(":")[0] not in ("localhost", "127.0.0.1")
        or request.headers.get("Sec-Fetch-Site") == "cross-site"
    ):
        abort(403)


def identity(portal=None, revenue=False):
    if not issuer and portal:
        return "sandbox", "demo-" + portal, [portal]
    if not issuer:
        return "sandbox", "operator", ["admin"]
    try:
        token = access.token(db)
        claims = jwt.decode(
            token,
            jwks.get_signing_key_from_jwt(token).key,
            algorithms=["RS256"],
            audience=d.slug,
            issuer=issuer,
            options={"require": ["exp", "sub", "tenant"]},
        )
        roles = claims["resource_access"][d.slug]["roles"]
        if "revenue_partner" in roles:
            if (
                not revenue or set(roles) != {"revenue_partner"}
                or not isinstance(claims["tenant"], str) or not claims["tenant"]
            ):
                abort(403)
            return claims["tenant"], claims["sub"], roles
        if (
            not isinstance(claims["tenant"], str)
            or not claims["tenant"]
            or (
                portal
                and (
                    portal not in roles or set(roles) & {"admin", "reader", "operator"}
                )
            )
            or (
                not portal
                and (
                    set(roles) & set(experience.EXTERNAL)
                    or not set(roles) & {"admin", "operator", "reader"}
                )
            )
        ):
            abort(403)
        return claims["tenant"], claims["sub"], roles
    except Forbidden:
        raise
    except Exception:
        abort(401)


access.install(app, db, issuer)
exchange.install(app, db, lambda: identity(), billing, issuer)
ops.install(app, lambda: identity(), db)
billing.install(app, db, lambda: identity(), dsn)
agents.install(app, db, identity)
if os.getenv("MODE") == "deployed" and (
    not os.getenv("STRIPE_KEY")
    or not os.getenv("PUBLIC_URL", "").startswith("https://")
):
    raise RuntimeError("Deployed mode requires billing and public HTTPS origin")
if os.getenv("MODE") == "deployed" or os.getenv("BILLING_MODE") == "live":
    import preflight

    errors = preflight.inspect(os.environ, billing.PLANS)
    if errors:
        raise RuntimeError(", ".join(errors))
if os.getenv("STRIPE_KEY"):
    live = os.getenv("BILLING_MODE") == "live"
    if (
        not issuer
        or not os.getenv("STRIPE_WEBHOOK")
        or not os.environ["STRIPE_KEY"].startswith("sk_live_" if live else "sk_test_")
    ):
        raise RuntimeError(
            "Use authenticated deployment with matching processor environment"
        )
    for plan in billing.PLANS:
        billing.price(plan)


@app.get("/ready")
def ready():
    with db() as q:
        q("SELECT 1")
        if not schema.current(q):
            return {"ok": False, "error": "Schema migration required"}, 503
        if issuer and os.getenv("READY_REQUIRE_HEARTBEATS") == "1":
            status = integrations.status(q, os.environ["AUTOMATION_TENANT"])
            if status["warnings"]:
                return {"ok": False, "error": "Runtime dependency unavailable", "warnings": status["warnings"]}, 503
    return {"ok": True}


@app.get("/metrics")
def metrics():
    observability.authorized_metrics()
    with db() as q:
        rows = q("SELECT component,stamp FROM runtime_health").fetchall()
        fanout = q("SELECT state,count(*) FROM fanout GROUP BY state").fetchall()
        extra = [
            "# TYPE medops_schema_current gauge",
            "medops_schema_current " + str(int(schema.current(q))),
            "# TYPE medops_runtime_heartbeat_age_seconds gauge",
        ]
        now = int(time.time())
        extra += [
            'medops_runtime_heartbeat_age_seconds{component="%s"} %s' % (name, max(0, now - stamp))
            for name, stamp in rows
        ]
        extra.append("# TYPE medops_fanout_items gauge")
        extra += ['medops_fanout_items{state="%s"} %s' % (state, count) for state, count in fanout]
    return observability.render("\n".join(extra)), 200, {"Content-Type": "text/plain; version=0.0.4; charset=utf-8", "Cache-Control": "no-store"}


def today():
    return dt.datetime.now(dt.timezone.utc).date()


def change(tenant, actor, action=None, p=None, rev=None, key=None, roles=(), internal=False):
    if action is None:
        with db() as q:
            snapshot = schema.read(q, tenant)
        if snapshot:
            return snapshot
    with db() as q:
        q(
            "INSERT INTO spaces VALUES (?,0,?) ON CONFLICT DO NOTHING",
            (tenant, json.dumps(d.seed(today()) if not issuer else d.blank())),
        )
        n, raw = q(
            "SELECT rev,body FROM spaces WHERE tenant=?"
            + (" FOR UPDATE" if dsn and not schema.normalized() else ""),
            (tenant,),
        ).fetchone()
        s = schema.load_body(
            raw,
            q("SELECT body FROM claim_records WHERE tenant=? ORDER BY ordinal,id", (tenant,)).fetchall(),
        )
        import copy
        before_state = copy.deepcopy(s) if audit.enabled() and action else None
        if action:
            if key:
                token = hashlib.sha256(key.encode()).hexdigest()
                body = {k: v for k, v in (p or {}).items() if k != "_external"}
                fingerprint = hashlib.sha256(
                    json.dumps(
                        [actor, action, body], sort_keys=True, separators=(",", ":")
                    ).encode()
                ).hexdigest()
                original = q(
                    "SELECT fingerprint FROM command_keys WHERE tenant=? AND token=?",
                    (tenant, token),
                ).fetchone()
                if original:
                    if original[0] != fingerprint:
                        raise ValueError(
                            "Idempotency key already used for another request"
                        )
                    return s, n
                if key in s.get("keys", []):
                    return s, n
            if rev is not None and rev != n:
                raise ValueError("Another update arrived. Refresh and retry.")
            prior_alerts = experience.alert_keys(s)
            if action == "tick":
                imported=False
                if issuer and tenant==os.getenv("MEDOPS_COMPANY_TENANT"):
                    try:
                        imported=outreach.intake(s,tenant,today())
                    except Exception:
                        app.logger.error("Organization batch held. Check authorization, signature, scope and sequence.")
                reconciled = billing.reconcile(q, s, tenant, today())
                tripped = (
                    autonomy.assess(q, tenant, s, str(today()), int(time.time()))
                    if issuer
                    else False
                )
                followed = suite.tick(
                    s,
                    today(),
                    tenant,
                    bool(issuer and autonomy.read(s).get("mode") == "exception"),
                )
                if (
                    not d.tick(s, today())
                    and not imported
                    and not reconciled
                    and not followed
                    and not tripped
                ):
                    agents.schedule(q, tenant, s, today())
                    return s, n
            else:
                if action == "share_claim" and not readiness_ai.registered(
                    tenant, p["subject"], p["role"], today()
                ):
                    raise ValueError("Portal directory approval required")
                if action in ("interop_import", "interop_status"):
                    if not internal:
                        abort(403)
                    p = dict(id=medplum_sync.project_claim(s, action, p, today()))
                elif action in experience.ACTIONS:
                    experience.apply(s, action, p, actor, today())
                elif action in regulatory.ACTIONS:
                    try:
                        regulatory.apply(
                            s, action, p, actor, bool(issuer), today(), tenant
                        )
                    except OSError:
                        raise ValueError(
                            "Check filing storage and journal before retry"
                        ) from None
                    p = dict(id=action)
                elif action in pop_review.ACTIONS:
                    pop_review.apply(
                        s, action, p, actor, bool(issuer), today(), tenant, roles
                    )
                    p = dict(id=action)
                elif action in pathways.ACTIONS:
                    pathways.apply(s, action, p, actor, bool(issuer), today(), tenant)
                    p = dict(id=action)
                elif action in iq_operations.ACTIONS:
                    iq_operations.apply(s, action, p, actor, tenant, today())
                    p = dict(id=action)
                elif action in iq_bridge.ACTIONS:
                    iq_bridge.apply(s, action, p, actor, bool(issuer), today(), tenant)
                    p = dict(id=action)
                elif action in chart_intelligence.ACTIONS:
                    chart_intelligence.apply(
                        s, action, p, actor, bool(issuer), today(), tenant
                    )
                    p = dict(id=action)
                elif action in population.ACTIONS:
                    population.apply(s, action, p, actor, bool(issuer), today())
                    p = dict(id=action)
                elif action in health_ops.ACTIONS:
                    p = dict(id=health_ops.apply(s, action, p, actor, today()))
                elif action in outreach.ACTIONS:
                    outreach.apply(s, action, p, actor, today())
                    p = dict(id=action)
                elif action == "cert_refresh":
                    report = p["_external"]
                    prior = s.get("certification", {})
                    if prior.get("at", 0) > report["at"]:
                        return s, n
                    s["certification"] = report
                    if not report["verified"]:
                        autonomy.assess(q, tenant, s, str(today()), int(time.time()))
                    p = {"id": "verified" if report["verified"] else "held"}
                elif action in autonomy.ACTIONS:
                    if action == "status_once":
                        from common import find, require

                        require(
                            issuer
                            and payer.configured(tenant)
                            and os.getenv("MEDOPS_STATUS") == "enabled"
                        )
                        autonomy.require_send(q, tenant, s, str(today()))
                        row = find(s["items"], p)
                        payer.queue(row, "status", p, today(), actor)
                        row["requests"][-1]["manual"] = True
                        row["requests"][-1]["until"] = str(today())
                    else:
                        autonomy.apply(q, tenant, s, action, p, actor, str(today()))
                        p = dict(id=action)
                elif action == "dispatch_control":
                    assurance.control(q, tenant, s, p, actor, bool(issuer))
                    if issuer and p["mode"] == "Pause":
                        autonomy.demote(
                            q, tenant, s, "Dispatch paused", int(time.time())
                        )
                    p = {"id": p["mode"]}
                elif action == "peer_import":
                    assurance.import_peer(s, p, today(), tenant)
                    p = {"id": "peer"}
                elif action == "evidence_link":
                    clinical_links.attach(s, p, actor)
                elif action == "import_278":
                    clinical_links.import_decision(q, tenant, s, p, actor, bool(issuer))
                elif action == "policy_import":
                    suite.ingest(s, p, today())
                elif action in suite.ACTIONS:
                    if issuer and (
                        action == "auth_send"
                        or (
                            action == "follow_schedule" and p.get("mode") == "Automatic"
                        )
                    ):
                        autonomy.require_send(
                            q, tenant, s, str(today()), action == "follow_schedule"
                        )
                    suite.apply(s, action, p, today(), actor, tenant, bool(issuer))
                    if action in ("profile_add", "episode_add", "visit_add"):
                        table = {
                            "profile_add": "profiles",
                            "episode_add": "episodes",
                            "visit_add": "visits",
                        }[action]
                        p = dict(id=s[table][-1]["id"])
                    if action in ("publish_rule", "screen", "audit_batch"):
                        records = {
                            "publish_rule": "rules",
                            "screen": "screens",
                            "audit_batch": "audits",
                        }
                        p = dict(id=s[records[action]][-1]["id"])
                elif action == "connector":
                    specialist.merge(s, p, p["_external"], today())
                else:
                    if (
                        issuer
                        and d.slug == "carebridge-africa"
                        and action in ("settle", "refund")
                    ):
                        abort(403)
                    if (
                        issuer
                        and d.slug == "carebridge-africa"
                        and action in ("request", "confirm", "complete")
                        and not billing.valid(q, tenant, p["id"])
                    ):
                        abort(app.response_class("Payment required", status=402))
                    if action in ("approve", "file", "dispatch", "payer_start"):
                        suite.check_contract(s, p)
                        if action != "payer_start" or any(
                            x["id"] == p.get("id")
                            and x.get("requests")
                            and x["requests"][-1]["kind"] == "appeal"
                            for x in s["items"]
                        ):
                            chart_intelligence.guard(s, p.get("id"))
                            if issuer:
                                iq_operations.guard(s, p.get("id"), tenant, today())
                        if issuer:
                            suite.specialties.hold_unreviewed(s, action, p)
                    if issuer and action in ["approve", "review", "sign"]:
                        row = next(
                            (r for r in s["items"] if r["id"] == p.get("id")), {}
                        )
                        if actor in row.get("authors", []):
                            abort(403)
                    if action in ("payment", "allocate", "reverse"):
                        row = (
                            next(x for x in s["items"] if x["id"] == p["id"])
                            if any(x["id"] == p.get("id") for x in s["items"])
                            else None
                        )
                        if not row:
                            raise ValueError("Unknown claim")
                        before = row["paid"]
                        if (
                            action == "allocate"
                            and issuer
                            and actor == s.get("importer")
                        ):
                            abort(403)
                        if (
                            action == "reverse"
                            and issuer
                            and actor
                            in [
                                x.get("actor")
                                for x in row.get("postings", [])
                                if x["ref"] == p.get("ref", "").strip()
                            ]
                        ):
                            abort(403)
                    if action in (
                        "dispatch",
                        "inquiry",
                        "cancel",
                        "recheck",
                        "resolve",
                        "payer_start",
                        "payer_result",
                    ):
                        from common import find

                        row = find(
                            (
                                s["items"] + s.get("screens", [])
                                if action in ("payer_start", "payer_result")
                                else s["items"]
                            ),
                            p,
                        )
                        if action in ("dispatch", "inquiry"):
                            if not payer.configured(tenant):
                                raise ValueError("Connect an approved partner first")
                            if issuer:
                                autonomy.require_send(q, tenant, s, str(today()))
                            payer.queue(row, action, p, today(), actor)
                        else:
                            if action == "resolve":
                                p = dict(p, action="resolve", reviewer=actor)
                            if action in ("cancel", "recheck"):
                                p = dict(
                                    p,
                                    action=action,
                                    request=(
                                        row["requests"][-1]["id"]
                                        if row.get("requests")
                                        else ""
                                    ),
                                )
                            if (
                                action == "payer_start"
                                and row["requests"][-1]["kind"] == "authorization"
                                and row.get("policy")
                                != (suite.rule(s, row) or {}).get("id")
                            ):
                                p = dict(p, action="cancel")
                            if action == "payer_start" and issuer:
                                x = row["requests"][-1]
                                autonomy.require_send(
                                    q,
                                    tenant,
                                    s,
                                    str(today()),
                                    x["kind"] == "status" and not x.get("manual"),
                                )
                            if action == "payer_start" and s.get("paused"):
                                raise ValueError("Partner dispatch paused")
                            payer.update(row, p, dt.datetime.now(dt.timezone.utc))
                    else:
                        if issuer and action == "remit":
                            p = exchange.remit(q, tenant, actor, p.get("id"))
                        d.apply(s, action, p, today())
                    if action == "remit":
                        s["importer"] = actor
                        s["signed_remit"] = bool(
                            issuer and os.getenv("EDI_BANK_PUBLIC")
                        )
                    if action in ("payment", "allocate", "reverse"):
                        delta = row["paid"] - before
                        entry = uuid.uuid4().hex
                        sides = ["RecoveryClearing", "ClaimReceivables"]
                        if delta < 0:
                            sides.reverse()
                            item = next(
                                x
                                for x in row["postings"]
                                if x["ref"] == p["ref"].strip()
                            )
                            item.update(reversed_by=actor, reversal=entry)
                        else:
                            row["postings"][-1].update(
                                actor=actor,
                                journal=entry,
                                agreement=row.get("terms", {}).get("id"),
                                bank_verified=action == "allocate"
                                and (
                                    not issuer
                                    or bool(
                                        os.getenv("EDI_BANK_PUBLIC")
                                        and s.get("signed_remit")
                                    )
                                ),
                            )
                        q(
                            "INSERT INTO journals VALUES(?,?,?,?,?)",
                            (entry, tenant, *sides, abs(delta)),
                        )
                        integrations.stage(q, tenant, entry, 0, True)
                    if action in ["prepare", "evidence"]:
                        row = next(r for r in s["items"] if r["id"] == p["id"])
                        if actor not in row.setdefault("authors", []):
                            row["authors"].append(actor)
            agents.schedule(q, tenant, s, today())
            n += 1
            event = dict(
                id=uuid.uuid4().hex,
                at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                action=action,
                actor=actor,
                ref=(
                    s["items"][-1]["id"]
                    if action in ("new", "fhir", "connector")
                    else p.get("id", "") if p else ""
                ),
                rev=n,
            )
            if experience.alert_keys(s) - prior_alerts:
                notifications.enqueue(q, tenant)
            ops.notify(q, event)
            s["history"] = ([event] + s.get("history", []))[:100]
            if key:
                q(
                    "INSERT INTO command_keys(tenant,token,fingerprint,rev,created) VALUES(?,?,?,?,?)",
                    (tenant, token, fingerprint, n, int(time.time())),
                )
            schema.save(q, tenant, s, n, n - 1)
            audit.record(
                q, tenant, actor, action, (p or {}).get("id", ""), n,
                before_state, s, {"source": "workspace"},
                dsn=bool(dsn),
            )
            q(
                "INSERT INTO events(id,tenant,rev,body,created) VALUES(?,?,?,?,?)",
                (event["id"], tenant, n, json.dumps(event), int(time.time())),
            )
            integrations.stage(q, tenant, event["id"], n)
            command_center.enqueue(q, tenant, n)
        return s, n


@app.route("/api", methods=["GET", "POST"])
def api():
    tenant, actor, roles = identity()
    try:
        args = []
        enabled = billing.PRODUCTS
        if issuer and os.getenv("REQUIRE_PAYMENT", "1") == "1":
            with db() as q:
                enabled = billing.products(q, tenant)
        if request.method == "POST":
            if not issuer and (
                request.host.split(":")[0] not in ("127.0.0.1", "localhost")
                or request.headers.get("Sec-Fetch-Site") == "cross-site"
            ):
                abort(403)
            if not request.is_json or not request.headers.get("Idempotency-Key"):
                abort(400)
            data = request.json
            if (
                not isinstance(data, dict)
                or not isinstance(data.get("action"), str)
                or not isinstance(data.get("fields"), dict)
                or not all(isinstance(v, str) for v in data["fields"].values())
            ):
                abort(400)
            if not set(roles) & {"operator", "admin"}:
                abort(403)
            if (
                data["action"]
                in regulatory.ACTIONS
                | pop_review.ACTIONS
                | pathways.ACTIONS
                | iq_operations.ACTIONS
                | iq_bridge.ACTIONS
                | chart_intelligence.ACTIONS
                | population.ACTIONS
                | outreach.ACTIONS
                | health_ops.ACTIONS
                or data["action"] in d.admin
                or data["action"] in suite.ADMIN
                or data["action"] in autonomy.ACTIONS
                or data["action"]
                in (
                    "cert_refresh",
                    "dispatch_control",
                    "evidence_link",
                    "peer_import",
                    "import_278",
                )
            ) and "admin" not in roles:
                abort(403)
            if (
                not isinstance(data["action"], str)
                or not data["action"]
                or data["action"]
                in ("tick", "payer_start", "payer_result", "policy_import")
            ):
                abort(400)
            if (
                os.getenv("REQUIRE_PAYMENT", "1" if issuer else "0") == "1"
                and not (
                    data["action"] == "dispatch_control"
                    and data["fields"].get("mode") == "Pause"
                )
                and data["action"] != "mode_restrict"
                and not billing.CARE
            ):
                with db() as q:
                    if not billing.valid(q, tenant):
                        abort(app.response_class("Payment required", status=402))
            if (
                data["action"]
                in ("mode_request", "mode_approve", "status_once", "slo_import")
                and not issuer
            ):
                abort(403)
            if data["action"] == "mode_approve" and "operations_reviewer" not in roles:
                abort(403)
            if data["action"] in ("dispatch", "inquiry") and not issuer:
                abort(403)
            if issuer and data["action"] == "remit" and "edi_operator" not in roles:
                abort(403)
            if data["action"] == "import_278" and (
                not issuer or "edi_reviewer" not in roles
            ):
                abort(403)
            op = data["action"]
            if (
                op == "portal_request"
                or (op in experience.ADMIN and "admin" not in roles)
                or (op == "map_region" and "Risk" not in enabled)
            ):
                abort(403)
            if issuer and op in outreach.ACTIONS and tenant!=os.getenv("MEDOPS_COMPANY_TENANT"):
                abort(403)
            if op in regulatory.ACTIONS:
                required = (
                    "filing_reviewer"
                    if op in ("reg_approve", "reg_publish")
                    else "filing_operator"
                )
                if (
                    not issuer
                    or required not in roles
                    or "Risk" not in enabled
                    or data["fields"].get("product") not in enabled
                ):
                    abort(403)
            if (
                op in chart_intelligence.ACTIONS | {"iq_model"}
                and "Integrity" not in enabled
            ):
                abort(403)
            if (
                op
                in (
                    regulatory.ACTIONS
                    | pop_review.ACTIONS
                    | pathways.ACTIONS
                    | population.ACTIONS
                    | iq_bridge.ACTIONS
                    | {"iq_reference"}
                )
                - {"iq_release"}
                and "Risk" not in enabled
            ):
                abort(403)
            if data["action"] == "iq_fhir":
                if not issuer:
                    abort(403)
                existing, _ = change(tenant, actor)
                from common import find

                case = find(existing["items"], data["fields"])
                try:
                    data["fields"]["_external"] = chart_intelligence.inline(
                        tenant, case, data["fields"]
                    )
                except Exception:
                    raise ValueError(
                        "Check FHIR identity, document status and inline text"
                    ) from None
            if data["action"] == "cert_refresh":
                if not issuer or "operations_reviewer" not in roles:
                    abort(403)
                data["fields"] = {"_external": certification.probe(tenant)}
            if data["action"] == "evidence_link":
                from common import find

                existing, _ = change(tenant, actor)
                case = find(existing["items"], data["fields"])
                try:
                    data["fields"]["_external"] = clinical_links.evidence(
                        tenant, case["ehr"], case["name"], data["fields"]["document"]
                    )
                except (KeyError, requests.RequestException, ValueError, TypeError):
                    return {
                        "error": "Review FHIR endpoint, document and patient match"
                    }, 422
            if op in health_ops.ACTIONS:
                current, _ = change(tenant, actor)
                if not health_ops.permitted(current,op,data["fields"],enabled):
                    abort(403)
                if op=="review_probe":
                    try:
                        data["fields"]["_external"]=ehr_network.discover(tenant,data["fields"]["id"])
                    except (KeyError,ValueError,TypeError,AttributeError,requests.RequestException,RecursionError):
                        return {"error":"Verify FHIR tenant, configuration, access and server capabilities"},422
            if data["action"] == "connector":
                if "admin" not in roles:
                    abort(403)
                if d.slug != "govwiniq" and os.getenv("FHIR_TENANT") != tenant:
                    abort(403)
                try:
                    data["fields"]["_external"] = (
                        specialist.fetch(data["fields"], tenant)
                        if data["fields"].get("connection")
                        else specialist.fetch(data["fields"])
                    )
                except (requests.RequestException, KeyError):
                    return {
                        "error": "Connector unavailable or incomplete configuration"
                    }, 503
            args = [
                data["action"],
                data["fields"],
                int(data["rev"]),
                request.headers["Idempotency-Key"],
            ]
        s, n = change(tenant, actor, *args, roles=roles)
        view = display(s, tenant)
        branding=health_ops.active_brand(s,today())
        if branding and "Revenue" in enabled:
            view["suite"]["practice"].update(brand=branding["brand"],color=branding["accent"])
        if "admin" in roles:
            view["suite"]["certification"] = certification.status(s, tenant)
            view["suite"]["iq"] = iq_bridge.dashboard(
                s, tenant, today(), view["suite"]["certification"]
            )
            suite_data = view["suite"]
            suite_data["review_runs"]=health_ops.visible(s,enabled)
            suite_data["review_examples"]={k:v for k,v in review_examples.examples().items() if health_ops.PRODUCTS[k] in enabled}
            if "Revenue" in enabled:
                suite_data["ehr_routes"]=ehr_network.aliases()
            iq = suite_data["iq"]
            for card in iq["cards"]:
                card["included"] = card["name"] in enabled
            cases = {}
            if "Risk" in enabled:
                reports = population.dashboard(s)
                iq_operations.benchmarks(s, reports, tenant, today())
                cases = iq_operations.followup(s, iq["links"], reports)
                suite_data["populations"] = reports
                suite_data["pathways"] = pathways.dashboard(
                    s, tenant, today(), bool(issuer)
                )
                if issuer and set(roles) & {"filing_reviewer", "filing_operator"}:
                    byid = {x["id"]: x for x in s.get("populations", [])}
                    for panel in suite_data["pathways"]:
                        panel["filings"] = regulatory.visible(
                            byid[panel["id"]], panel["product"]
                        )
                        panel["operator"] = "filing_operator" in roles
                        panel["reviewer"] = "filing_reviewer" in roles
                if request.method == "POST" and data["action"] == "rq_export":
                    suite_data["export"] = pathways.download(
                        s, data["fields"], actor, today(), tenant, bool(issuer)
                    )
            else:
                iq["links"] = []
            if "Integrity" in enabled:
                charts = chart_intelligence.summary(s)
                charts["monitor"] = iq_operations.metrics(s, tenant, today())
                for chart in charts["charts"]:
                    chart.pop("shadow", None)
                    chart["plan_reviews"] = cases.get(chart["id"], [])
                suite_data["intelligence"] = charts
            if not issuer or tenant==os.getenv("MEDOPS_COMPANY_TENANT"):
                suite_data["outreach"]=outreach.dashboard(s,today())
                suite_data["executive"]=outreach.executive(s,today(),suite_data["supervisor"],suite_data["certification"])
        if "admin" not in roles:
            practice = view["suite"]["practice"]
            view["suite"]["practice"] = {
                k: v for k, v in practice.items() if k in ("brand", "color")
            }
        return jsonify(
            **view,
            rev=n,
            history=s.get("history", []),
            demo=not issuer,
            experience=experience.panel(s, today(), roles, enabled, bool(issuer)),
            read_only=not bool(set(roles) & {"admin", "operator"}),
        )
    except (
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        OverflowError,
        AttributeError,
    ) as e:
        return (
            jsonify(error=str(e) if isinstance(e, ValueError) else "Invalid request"),
            422,
        )


def display(s, tenant=None):
    out = d.view(s, today(), bool(issuer and payer.configured(tenant)))
    if billing.CARE:
        for row in out["rows"]:
            if issuer:
                row["actions"] = [
                    a for a in row["actions"] if a not in ("settle", "refund")
                ]
            member = next((r for r in s["items"] if r["id"] == row["id"]), None)
            if member and member.get("booking") and member.get("slots"):
                row["detail"] += "\nAvailable (verify before booking)\n" + "\n".join(
                    member["slots"]
                )
    out["suite"] = suite.dashboard(s, today(), tenant)
    with db() as q:
        out["suite"]["supervisor"] = autonomy.status(q, tenant, s, str(today()))
    return out


@app.get("/mobile/overview")
def mobile_overview():
    """Tenant aggregates only. No per-claim data or drill-through payloads."""
    from collections import Counter

    tenant, actor, roles = identity()
    enabled = billing.PRODUCTS
    if issuer and os.getenv("REQUIRE_PAYMENT", "1") == "1":
        with db() as q:
            enabled = billing.products(q, tenant)
    if "Revenue" not in enabled:
        abort(403)
    s, revision = change(tenant, actor)
    day = today()
    active = [r for r in s["items"] if r["state"] != "Closed"]
    balances = Counter()
    statuses = Counter()
    for r in active:
        balances[r["reason"]] += r["amount"] - r["paid"]
        statuses[r["state"]] += 1
    result = dict(
        demo=not issuer,
        revision=revision,
        native_push="admin" in roles
        and os.getenv("MEDOPS_NATIVE_PUSH") == "enabled"
        and not os.getenv("MEDOPS_PILOT"),
        day=str(day),
        metrics=d.metrics(s, active),
        reasons=balances.most_common(),
        statuses=statuses.most_common(),
    )
    if "admin" in roles and "Quality" in enabled and "Risk" in enabled:
        reports = pathways.dashboard(s, tenant, day, bool(issuer))
        result["reviews"] = {}
        for area in ("Risk", "Quality"):
            tasks = [
                t
                for report in reports
                if report["product"] == area
                for t in report["tasks"]
            ]
            result["reviews"][area] = dict(
                total=len(tasks),
                reviewed=sum(t["state"] == "Reviewed" for t in tasks),
                overdue=sum(bool(t.get("overdue")) for t in tasks),
            )
    response = jsonify(result)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@app.get("/integration-status")
def integration_status():
    tenant, actor, roles = identity()
    if "admin" not in roles:
        abort(403)
    cached = stream.cache_revision(tenant)
    with db() as q:
        return jsonify(
            **integrations.status(q, tenant),
            cached=cached,
            activity=stream.activity(q, tenant),
            can_retry=bool(issuer and "operations_reviewer" in roles),
        )


@app.post("/integration-retry")
def integration_retry():
    tenant, actor, roles = identity()
    if not issuer or not {"admin", "operations_reviewer"} <= set(roles):
        abort(403)
    p = request.get_json()
    if not isinstance(p, dict) or not all(
        isinstance(p.get(k), str) and p[k].strip() and len(p[k]) <= 150
        for k in ("destination", "source", "ticket")
    ):
        abort(400)
    with db() as q:
        if not integrations.retry(
            q, tenant, p["destination"], p["source"], actor, p["ticket"]
        ):
            abort(409)
    return {"queued": True}


@app.get("/health")
def health():
    return {"name": d.slug, "ready": True}


@app.post("/population-guide")
def population_guide():
    from common import find

    tenant, actor, roles = identity()
    if "admin" not in roles or "Risk" not in products_for(tenant):
        abort(403)
    try:
        p = request.get_json()
        state, rev = change(tenant, actor)
        if p["rev"] != rev:
            abort(409)
        plan = find(state["populations"], p)
        pop_review.check(state, plan, tenant, today(), bool(issuer))
        task = find(pathways.candidates(plan, "Risk"), dict(id=p["task"]))
        if "signal" not in task:
            abort(400)
        result = pop_review.guide(task)
        with db() as q:
            q(
                "INSERT INTO advice_log VALUES(?,?,?,?,?,?)",
                (tenant, actor, task["id"], rev, str(today()), json.dumps(result)),
            )
        return jsonify(result)
    except (ValueError, KeyError, TypeError, AttributeError):
        abort(400)


@app.get("/")
@app.get("/<name>")
def staticfile(name="index.html"):
    return send_from_directory("web", name)


def sweep():
    if issuer:
        try:
            certification.refresh(change)
        except Exception:
            app.logger.error("Payer refresh unavailable")
        try:
            autonomy.sync_report(change)
        except Exception:
            app.logger.error("SLO import failed. Check signed monitoring artifact.")
    with db() as q:
        tenants = q("SELECT tenant FROM spaces").fetchall()
    for (tenant,) in tenants:
        change(tenant, "scheduler", "tick", {})
    if issuer:
        try:
            suite.poll_policies(change)
        except Exception:
            app.logger.error(
                "Policy feed failed. Confirm feed format and version history."
            )
        exchange.work(db)
        try:
            edi_inbox.poll(db)
        except Exception:
            app.logger.error(
                "EDI mailbox not advanced. Check partner configuration and inbox availability."
            )
        payer.work(db, change, True)
    agents.work(db, 5)
    retention.enforce(db)
    ops.drain(db)
    notifications.drain(db)


def products_for(tenant):
    if issuer and os.getenv("REQUIRE_PAYMENT", "1") == "1":
        with db() as q:
            return billing.products(q, tenant)
    return billing.PRODUCTS


medplum_sync.install(app, db, lambda: identity(), products_for, bool(issuer))
simulation_lab.install(app, db, lambda: identity(), products_for)
revenue_api.install(app, db, lambda: identity(revenue=True) if issuer else identity(), products_for, bool(issuer))

command_center.install(
    app,
    db,
    lambda: identity(),
    change,
    products_for,
    lambda: today(),
    lambda: bool(issuer),
)

experience.install(
    app,
    db,
    lambda: identity(),
    lambda role: identity(role),
    change,
    lambda: today(),
    products_for,
)


decision_support.install(
    app, db, lambda: identity(), change, lambda: today(), products_for
)

observability.install(app)
audit.install(app, db, lambda: identity())
retention.install(app, db, lambda: identity())


@app.get("/audit")
def audit_review():
    tenant, actor, roles = identity()
    if "admin" not in roles:
        abort(403)
    with db() as q:
        rows = q(
            "SELECT event_id,seq,actor,action,subject,rev,at,request_id,event_hash,changes,metadata "
            "FROM audit_events WHERE tenant=? ORDER BY seq DESC LIMIT 200",
            (tenant,),
        ).fetchall()
        return {
            "verified": audit.verify(q, tenant),
            "events": [
                dict(event_id=r[0], seq=r[1], actor=r[2], action=r[3], subject=r[4], rev=r[5], at=r[6], request_id=r[7], event_hash=r[8], changes=json.loads(r[9]), metadata=json.loads(r[10]))
                for r in rows
            ],
        }


@app.route("/mobile/tasks", methods=["GET", "POST"])
def mobile_tasks():
    tenant, actor, roles = identity()
    if not set(roles) & {"admin", "operator"} or "Revenue" not in products_for(tenant):
        abort(403)
    try:
        if request.method == "POST":
            p = request.get_json()
            action = p["action"]
            fields = p["fields"]
            key = request.headers.get("Idempotency-Key", "")
            if (
                action not in ("note", "prepare", "escalate")
                or not key
                or len(key) > 100
            ):
                abort(400)
            if not isinstance(fields, dict) or not all(
                isinstance(v, str) for v in fields.values()
            ):
                abort(400)
            s, n = change(tenant, actor, action, fields, int(p["rev"]), key)
        else:
            s, n = change(tenant, actor)
        tasks = [
            dict(
                id=c["id"],
                name=c["name"],
                due=c["due"],
                owner=c["owner"],
                status=c["state"],
                escalated=bool(c.get("escalation", {}).get("active")),
            )
            for c in s["items"]
            if c["state"] != "Closed" and not payer.pending(c)
        ]
        response = jsonify(revision=n, tasks=sorted(tasks, key=lambda c: c["due"]))
        response.headers["Cache-Control"] = "private, no-store"
        return response
    except (KeyError, ValueError, TypeError, AttributeError):
        return dict(error="Refresh and check the current claim before retrying."), 409


if __name__ == "__main__":
    import sys, threading

    if "interop" in sys.argv:
        if not (dsn and issuer):
            raise RuntimeError("Exchange requires PostgreSQL and OIDC")
        medplum_sync.worker(db, change, products_for)
    elif "analytics" in sys.argv:
        while True:
            command_center.drain(db, change, products_for, today(), bool(issuer))
            healthcheck.beat("analytics")
            time.sleep(1)
    elif "sweep" in sys.argv:
        sweep()
        integrations.beat(db, "cron")
        if integrations.targets() and os.getenv("OUTBOX_MODE") != "dedicated":
            from integrations import publish

            publish()
    else:

        def loop():
            while True:
                time.sleep(30)
                try:
                    sweep()
                except Exception:
                    app.logger.exception("Sweep failed")

        threading.Thread(target=loop, daemon=True).start()
        app.run(host="127.0.0.1", port=int(os.getenv("PORT", "8111")), threaded=True)

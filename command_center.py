"""Versioned reusable projections, analytical jobs and staff dispositions."""

import gzip, json, os, time, datetime as dt, re
from functools import lru_cache
from threading import Lock
from flask import request, abort, jsonify, Response
from common import require, text
from cms_v28 import digest
import analytic_lab as lab, command_agents as agents, readiness_ai, model_router

import iq_outcomes

ENGINE = "command-2"


def init(q):
    q(
        "CREATE TABLE IF NOT EXISTS analytical_models(tenant TEXT,version TEXT,day TEXT,status TEXT,body TEXT,PRIMARY KEY(tenant,version,day))"
    )
    q(
        "CREATE TABLE IF NOT EXISTS analytical_jobs(tenant TEXT PRIMARY KEY,rev BIGINT,queued DOUBLE PRECISION,retry DOUBLE PRECISION,failures INTEGER)"
    )
    q(
        "CREATE TABLE IF NOT EXISTS analytical_views(tenant TEXT PRIMARY KEY,rev BIGINT,signature TEXT,created DOUBLE PRECISION,body TEXT)"
    )
    q(
        "CREATE TABLE IF NOT EXISTS analytical_audit(tenant TEXT,run TEXT,kind TEXT,actor TEXT,at DOUBLE PRECISION,body TEXT, PRIMARY KEY(tenant,run,kind))"
    )


def enqueue(q, tenant, rev):
    q(
        "INSERT INTO analytical_jobs VALUES(?,?,?,0,0) ON CONFLICT(tenant) DO UPDATE SET rev=excluded.rev,queued=excluded.queued,retry=0,failures=0",
        (tenant, rev, time.time()),
    )


@lru_cache(1)
def fixture():
    return lab.demo()


def settings(tenant, day, live):
    if not live:
        return fixture()
    try:
        settings = readiness_ai.signed("command-inputs", tenant, day)
        if not isinstance(settings, dict) or settings.get("synthetic") is not False:
            return {}
        if settings.get("calibration", {}).get("model") != digest(settings.get("twin")):
            settings.pop("calibration", None)
        return settings
    except (TypeError, ValueError, AttributeError):
        return {}


@lru_cache(1)
def fixture_hash():
    return digest(fixture())


def fixture_marker():
    return fixture() if fixture.cache_info().currsize else None


def signature(day, config, enabled):
    return digest(
        [
            ENGINE,
            str(day),
            sorted(enabled),
            fixture_hash() if config is fixture_marker() else digest(config),
            os.getenv("IMAGE"),
            os.getenv("MEDOPS_IQ_AUTHORITY"),
        ]
    )


def refresh(db, change, tenant, actor, day, enabled, live, config):
    state, rev = change(tenant, actor)
    sig = signature(day, config, enabled)
    c = agents.inputs(state, day, tenant, enabled, live)
    reports = agents.run(c, config, live)
    twin = config.get("twin")
    if twin and config.get("use_workspace_backlog") is True:
        twin = dict(twin, backlog=sum(r["state"] != "Closed" for r in c["valid"]))
    run = digest([tenant, sig, rev])
    now = time.time()
    snapshot = dict(
        run=run,
        revision=rev,
        version=ENGINE,
        created=now,
        synthetic=not live,
        agents=reports,
        twin=twin,
        fleet=config.get("fleet"),
        cohort=(
            config.get("trajectory", {}).get("initial") if "Risk" in enabled else None
        ),
    )
    with db() as q:
        # A newly committed revision must never be overwritten by a slow computation.
        row = q("SELECT rev FROM spaces WHERE tenant=?", (tenant,)).fetchone()
        if not row or row[0] != rev:
            raise ValueError("Workspace changed")
        queued = q(
            "SELECT queued FROM analytical_jobs WHERE tenant=? AND rev=?", (tenant, rev)
        ).fetchone()
        snapshot["lag_ms"] = round(max(0, now - queued[0]) * 1000) if queued else None
        body = json.dumps(snapshot, allow_nan=False)
        q(
            "INSERT INTO analytical_views VALUES(?,?,?,?,?) ON CONFLICT(tenant) DO UPDATE SET rev=excluded.rev,signature=excluded.signature,created=excluded.created,body=excluded.body WHERE analytical_views.rev<=excluded.rev",
            (tenant, rev, sig, now, body),
        )
        governance = reports["Model governance"]
        q(
            "INSERT INTO analytical_models VALUES(?,?,?,?,?) ON CONFLICT(tenant,version,day) DO UPDATE SET status=excluded.status,body=excluded.body",
            (
                tenant,
                sig,
                str(day),
                governance["status"],
                json.dumps(governance["metrics"]),
            ),
        )
        for name, r in reports.items():
            q(
                "INSERT INTO analytical_audit VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                (
                    tenant,
                    run,
                    "agent/" + name,
                    "scheduler",
                    now,
                    json.dumps(
                        dict(
                            revision=rev,
                            version=ENGINE,
                            status=r["status"],
                            result=digest(r),
                        )
                    ),
                ),
            )
        q("DELETE FROM analytical_jobs WHERE tenant=? AND rev=?", (tenant, rev))
    return snapshot


def drain(db, change, products, day, live):
    with db() as q:
        work = q(
            "SELECT tenant,rev,failures FROM analytical_jobs WHERE retry<=? ORDER BY queued LIMIT 20",
            (time.time(),),
        ).fetchall()
    for tenant, rev, n in work:
        # Claim only the observed revision. A new mutation resets the lease.
        with db() as q:
            claimed = q(
                "UPDATE analytical_jobs SET retry=? WHERE tenant=? AND rev=? AND retry<=?",
                (time.time() + 60, tenant, rev, time.time()),
            )
            if not claimed.rowcount:
                continue
        try:
            enabled = products(tenant)
            if "Revenue" not in enabled:
                with db() as q:
                    q(
                        "DELETE FROM analytical_jobs WHERE tenant=? AND rev=?",
                        (tenant, rev),
                    )
                continue
            refresh(
                db,
                change,
                tenant,
                "scheduler",
                day,
                enabled,
                live,
                settings(tenant, day, live),
            )
        except Exception:
            import logging

            logging.warning("Analytics projection failed. Retrying with backoff.")
            with db() as q:
                q(
                    "UPDATE analytical_jobs SET failures=failures+1,retry=? WHERE tenant=? AND rev=?",
                    (time.time() + min(300, 2 ** min(9, n)), tenant, rev),
                )


def query(prompt, reports):
    vocabulary = {
        "denial": "Denials",
        "payer": "Contract intelligence",
        "margin": "Contract intelligence",
        "workload": "Workforce",
        "staff": "Workforce",
        "coding": "Coding integrity",
        "overdue": "Workforce",
        "coverage": "Geospatial",
        "access": "Geospatial",
        "quality": "Quality",
        "data": "Data quality",
        "evidence": "Clinical evidence",
        "payment": "Revenue",
        "revenue": "Revenue",
        "balance": "Revenue",
        "population": "Population",
        "model": "Model governance",
        "drift": "Model governance",
        "summary": "Executive",
        "executive": "Executive",
    }
    words = [
        (w if w in vocabulary else w.removesuffix("s"))
        for w in re.findall("[a-z]+", prompt.lower())
        if (w if w in vocabulary else w.removesuffix("s")) in vocabulary
    ]
    require(words, "Ask about balances, denials, evidence, coverage or workload")
    decision, votes = model_router.consensus(
        "Select the best analytical workstream.", words, dict(agent=list(reports))
    )
    name = decision["agent"] if decision else vocabulary[words[0]]
    return dict(
        agent=name,
        answer=reports[name]["summary"],
        action=reports[name]["action"],
        votes=votes,
    )


def scenario(config, p):
    require(config.get("twin"), "Provide approved inputs")
    base = config["twin"]
    require(set(p["changes"]) <= set(base))
    trial = {**base, **p["changes"]}
    calibration = config.get("calibration")
    current = iq_outcomes.adjust(lab.cashflow(base), calibration)
    future = iq_outcomes.adjust(lab.cashflow(trial), calibration)
    cost = agents.margins(config.get("contracts", []), p.get("rate", 0))
    return dict(
        baseline=current,
        scenario=future,
        contracts=cost,
        delta=future["net_cents"][1] - current["net_cents"][1],
    )


def install(app, db, identity, change, products, day, live):
    cache = {}
    mutex = Lock()

    def dashboard(raw, compressed):
        headers = {"Cache-Control": "private, no-store", "Vary": "Accept-Encoding"}
        if compressed and request.accept_encodings["gzip"] > 0:
            headers["Content-Encoding"] = "gzip"
            raw = compressed
        return Response(raw, mimetype="application/json", headers=headers)

    @app.route("/command", methods=["GET", "POST"])
    def handle():
        tenant, actor, roles = identity()
        if "admin" not in roles:
            abort(403)
        enabled = products(tenant)
        if "Revenue" not in enabled:
            abort(403)
        t = day()
        config = settings(tenant, t, live())
        sig = signature(t, config, enabled)
        cachekey = (tenant, sig)
        if request.method == "GET":
            with mutex:
                prior = cache.get(cachekey)
            if prior and time.monotonic() - prior[0] < 0.35:
                return dashboard(prior[1], prior[2])
        with db() as q:
            row = q(
                "SELECT v.body FROM analytical_views v JOIN spaces s ON v.tenant=s.tenant AND v.rev=s.rev WHERE v.tenant=? AND v.signature=?",
                (tenant, sig),
            ).fetchone()
        try:
            snap = (
                json.loads(row[0])
                if row
                else refresh(db, change, tenant, actor, t, enabled, live(), config)
            )
            run = snap["run"]
            if request.method == "GET":
                with db() as q:
                    snap["decisions"] = {
                        k[7:]: json.loads(v)
                        for k, v in q(
                            "SELECT kind,body FROM analytical_audit WHERE tenant=? AND run=? AND substr(kind,1,7)='review/'",
                            (tenant, run),
                        ).fetchall()
                    }
                raw = json.dumps(snap, separators=(",", ":"), allow_nan=False).encode()
                compressed = (
                    gzip.compress(raw, compresslevel=1, mtime=0)
                    if 2048 <= len(raw) < 256000
                    else None
                )
                if len(raw) < 256000:
                    with mutex:
                        if len(cache) >= 64:
                            cache.pop(next(iter(cache)))
                        cache[cachekey] = (time.monotonic(), raw, compressed)
                return dashboard(raw, compressed)
            p = request.get_json()
            if p["run"] != run:
                abort(409)
            op = p["action"]
            if op == "predict":
                version = snap["agents"]["Model governance"]["metrics"]["payment_model"]
                if version == "held":
                    abort(409)
                state, rev = change(tenant, actor)
                if rev != snap["revision"]:
                    abort(409)
                ctx = {"items": state["items"], "day": t, "held": 0}
                agents.data_quality(ctx)
                claim = next((x for x in ctx["valid"] if x["id"] == p["id"]), None)
                require(claim is not None)
                return jsonify(
                    model=version,
                    run=run,
                    **lab.explain(config["federation"]["weights"], claim)
                )
            if op == "ask":
                return jsonify(query(text(p, "question", 240), snap["agents"]))
            if op == "project":
                if "Risk" not in enabled:
                    abort(403)
                cohort = config["trajectory"]
                result = dict(
                    timeline=iq_outcomes.project(
                        cohort["model"], cohort["initial"], p["steps"]
                    )
                )
                key = "cohort/" + digest([actor, p])
                audit = dict(
                    steps=p["steps"],
                    model=digest(cohort["model"]),
                    output=digest(result),
                )
            elif op == "simulate":
                result = scenario(dict(config, twin=snap["twin"]), p)
                key = "twin/" + digest([actor, p])
                audit = dict(
                    inputs=p["changes"],
                    rate=p.get("rate", 0),
                    delta=result["delta"],
                    model=ENGINE,
                )
            elif op == "review":
                name = p["agent"]
                require(
                    name in snap["agents"]
                    and snap["agents"][name]["status"] == "Review"
                    and p["decision"] in ("Acknowledged", "Escalated")
                )
                key = "review/" + name
                result = audit = dict(
                    decision=p["decision"], reference=text(p, "reference", 80)
                )
            else:
                abort(400)
            with db() as q:
                if (
                    q("SELECT rev FROM spaces WHERE tenant=?", (tenant,)).fetchone()[0]
                    != snap["revision"]
                ):
                    abort(409)
                inserted = q(
                    "INSERT INTO analytical_audit VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                    (tenant, run, key, actor, time.time(), json.dumps(audit)),
                )
                if not inserted.rowcount and op == "review":
                    abort(409)
            with mutex:
                cache.pop(cachekey, None)
            return jsonify(result)
        except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
            return (
                jsonify(error="Check the inputs, approval or workspace revision."),
                422,
            )

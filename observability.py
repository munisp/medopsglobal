"""PHI-safe request logs, traces, metrics, and bounded per-principal rate limits."""

import datetime as dt, hashlib, hmac, json, logging, os, re, threading, time, uuid
from flask import g, request, Response
import audit

_LOCK = threading.Lock()
_COUNTERS = {}
_HISTOGRAMS = {}
_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60)
_LIMITS = {}


def _counter(name, labels=(), amount=1):
    key = (name, tuple(labels))
    with _LOCK:
        _COUNTERS[key] = _COUNTERS.get(key, 0) + amount


def _observe(name, value, labels=()):
    key = (name, tuple(labels))
    with _LOCK:
        histogram = _HISTOGRAMS.setdefault(key, {"count": 0, "sum": 0.0, "buckets": [0] * len(_BUCKETS)})
        histogram["count"] += 1
        histogram["sum"] += value
        for index, boundary in enumerate(_BUCKETS):
            if value <= boundary:
                histogram["buckets"][index] += 1


def _principal():
    address = request.access_route[0] if os.getenv("TRUST_PROXY") == "1" and request.access_route else (request.remote_addr or "unknown")
    credential = request.headers.get("Authorization", "") or request.cookies.get(next(iter(request.cookies.keys()), ""), "")
    digest = hashlib.sha256(credential.encode()).hexdigest()[:16] if credential else "anonymous"
    return address + ":" + digest


def _category(method, path):
    if path == "/events/stripe":
        return "webhook", int(os.getenv("RATE_LIMIT_WEBHOOK", "240"))
    if path in ("/login", "/callback"):
        return "login", int(os.getenv("RATE_LIMIT_LOGIN", "20" if os.getenv("MODE") == "deployed" else "600"))
    if method not in ("GET", "HEAD", "OPTIONS"):
        return "write", int(os.getenv("RATE_LIMIT_WRITE", "60" if os.getenv("MODE") == "deployed" else "10000"))
    return "read", int(os.getenv("RATE_LIMIT_READ", "240" if os.getenv("MODE") == "deployed" else "10000"))


def limited(method, path):
    category, maximum = _category(method, path)
    key = (_principal(), category)
    now = time.monotonic()
    with _LOCK:
        if len(_LIMITS) > 10000:
            for item, (_, stamps) in list(_LIMITS.items()):
                if not stamps or now - stamps[-1] > 120:
                    _LIMITS.pop(item, None)
        started, stamps = _LIMITS.setdefault(key, (now, []))
        if now - started >= 60:
            started, stamps = now, []
            _LIMITS[key] = (started, stamps)
        stamps[:] = [stamp for stamp in stamps if now - stamp < 60]
        if len(stamps) >= maximum:
            counter_key = ("medops_rate_limited_total", (("class", category),))
            _COUNTERS[counter_key] = _COUNTERS.get(counter_key, 0) + 1
            return True
        stamps.append(now)
    return False


def install(app):
    logger = logging.getLogger("medops.access")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO if os.getenv("MODE") == "deployed" or os.getenv("MEDOPS_ACCESS_LOG") == "1" else logging.WARNING)
    logger.propagate = False

    @app.before_request
    def begin():
        g.medops_started = time.monotonic()
        incoming = request.headers.get("X-Request-ID", "")
        g.medops_request_id = incoming if re.fullmatch(r"[A-Za-z0-9._-]{8,100}", incoming) else uuid.uuid4().hex
        audit.request_id(g.medops_request_id)
        trace = request.headers.get("traceparent", "")
        if not re.fullmatch(r"00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}", trace):
            trace = "00-%s-%s-01" % (uuid.uuid4().hex, uuid.uuid4().hex[:16])
        g.medops_traceparent = trace
        if limited(request.method, request.path):
            return Response(json.dumps({"error": "Rate limit exceeded"}), 429, {"Content-Type": "application/json", "Retry-After": "60"})

    @app.after_request
    def finish(response):
        started = getattr(g, "medops_started", time.monotonic())
        elapsed = max(0.0, time.monotonic() - started)
        request_id = getattr(g, "medops_request_id", "unavailable")
        trace = getattr(g, "medops_traceparent", "")
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["X-Frame-Options"] = "DENY"
        if request.is_secure or os.getenv("MODE") == "deployed":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if trace:
            response.headers["traceparent"] = trace
        route = request.endpoint or "unmatched"
        _counter("medops_http_requests_total", (("method", request.method), ("route", route), ("status", str(response.status_code))))
        _observe("medops_http_request_duration_seconds", elapsed, (("method", request.method), ("route", route)))
        logger.info(json.dumps({
            "ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds"),
            "level": "error" if response.status_code >= 500 else "info",
            "msg": "request", "request_id": request_id, "trace_id": trace.split("-")[1] if trace else "",
            "method": request.method, "route": route, "status": response.status_code,
            "duration_ms": round(elapsed * 1000, 3),
        }, separators=(",", ":")))
        return response


def authorized_metrics():
    import flask
    expected = os.getenv("METRICS_TOKEN", "")
    supplied = request.headers.get("Authorization", "")
    if not expected or not supplied.startswith("Bearer ") or not hmac.compare_digest(supplied[7:], expected):
        flask.abort(403)


def render(extra=""):
    def esc(value):
        return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

    def label_text(labels):
        return "{" + ",".join('%s="%s"' % (name, esc(value)) for name, value in labels) + "}" if labels else ""

    lines = []
    with _LOCK:
        counters = list(_COUNTERS.items())
        histograms = list(_HISTOGRAMS.items())
    for (name, labels), value in sorted(counters):
        lines.append("# TYPE %s counter" % name)
        lines.append(name + label_text(labels) + " " + str(value))
    for (name, labels), value in sorted(histograms):
        lines.append("# TYPE %s histogram" % name)
        for boundary, count in zip(_BUCKETS, value["buckets"]):
            lines.append(name + "_bucket" + label_text(tuple(labels) + (("le", str(boundary)),)) + " " + str(count))
        lines.append(name + "_bucket" + label_text(tuple(labels) + (("le", "+Inf"),)) + " " + str(value["count"]))
        lines.append(name + "_sum" + label_text(labels) + " " + str(value["sum"]))
        lines.append(name + "_count" + label_text(labels) + " " + str(value["count"]))
    if extra:
        lines.append(extra.rstrip())
    return "\n".join(lines) + "\n"

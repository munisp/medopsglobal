"""Bounded inference over enumerated operational signals. No claim text or identifiers."""

import json, os, re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
import requests
from common import require

DEFAULT = {"qwen": "qwen3:8b", "llama": "llama3.2:3b", "ergo_local": "amazon-ergo-1.0"}


def routes():
    names = list(
        dict.fromkeys(
            n.strip() for n in os.getenv("MEDOPS_MODELS", "").split(",") if n.strip()
        )
    )
    require(set(names) <= set(DEFAULT) | {"ergo"}, "Unsupported model route")
    return names


def infer(provider, prompt):
    if provider == "ergo":
        import boto3
        from botocore.config import Config

        require(os.getenv("MEDOPS_BEDROCK_APPROVED") == "yes")
        profile = os.getenv("ERGO_PROFILE", "us.amazon.ergo-1.0")
        require(profile == "us.amazon.ergo-1.0")
        runtime = boto3.client(
            "bedrock-runtime",
            region_name=os.getenv("AWS_REGION", "us-east-1"),
            config=Config(
                connect_timeout=3, read_timeout=16, retries={"total_max_attempts": 1}
            ),
        )
        out = runtime.converse(
            modelId=profile,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 1024},
        )
        raw = "".join(x.get("text", "") for x in out["output"]["message"]["content"])
    else:
        url = os.getenv(provider.upper() + "_URL", "http://127.0.0.1:11434").rstrip("/")
        endpoint = urlsplit(url)
        require(
            endpoint.scheme == "https"
            or endpoint.scheme == "http"
            and endpoint.hostname in ("localhost", "127.0.0.1", "::1")
        )
        model = os.getenv(provider.upper() + "_MODEL", DEFAULT[provider])
        require(not model.endswith("-cloud"))
        body = dict(
            model=model, messages=[dict(role="user", content=prompt)], stream=False
        )
        protocol = os.getenv(provider.upper() + "_PROTOCOL", "ollama")
        require(protocol in ("ollama", "openai"))
        if protocol == "ollama":
            body.update(format="json", options=dict(temperature=0, num_predict=700))
            if provider == "qwen":
                body["think"] = False
        else:
            body.update(
                response_format={"type": "json_object"}, max_tokens=700, temperature=0
            )
        key = os.getenv(provider.upper() + "_API_KEY")
        with requests.Session() as session:
            session.trust_env = False
            r = session.post(
                url + ("/api/chat" if protocol == "ollama" else "/v1/chat/completions"),
                headers={"Authorization": "Bearer " + key} if key else {},
                json=body,
                timeout=(3, 18),
                allow_redirects=False,
            )
            require(r.status_code == 200)
            obj = r.json()
            raw = (
                obj["message"] if protocol == "ollama" else obj["choices"][0]["message"]
            )["content"]
    require(isinstance(raw, str) and len(raw) < 5000)
    return json.loads(raw.strip().removeprefix("```json").removesuffix("```").strip())


def consensus(task, signals, choices, providers=None):
    names = routes() if providers is None else providers
    if not names:
        return None, []
    prompt = (
        "You support an administrative review. "
        + task
        + " Return exactly one JSON object with one allowed value for every field. No commentary. Allowed fields and values "
        + json.dumps(choices)
        + " Input "
        + json.dumps(signals)
    )

    def one(provider):
        try:
            result = infer(provider, prompt)
            require(
                isinstance(result, dict)
                and set(result) == set(choices)
                and all(
                    isinstance(v, str) and v in choices[k] for k, v in result.items()
                )
            )
            return json.dumps(result, sort_keys=True)
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        votes = list(pool.map(one, names))
    count = Counter(x for x in votes if x)
    best, n = count.most_common(1)[0] if count else (None, 0)
    accepted = n > len(names) // 2
    return (json.loads(best) if accepted else None), [
        dict(
            provider=k,
            state=(
                "unavailable"
                if v is None
                else "agreed" if accepted and v == best else "review"
            ),
        )
        for k, v in zip(names, votes)
    ]


def language_report(clean, report, groups, values, providers=None):
    return consensus(
        "Select a reporting query. Retain unspecified previous fields.",
        [clean, report],
        dict(group=groups, measure=values, status=["All", "Open", "Closed"]),
        providers,
    )


CHECKS = {
    "Authorization": ["Authorization dates", "Approved units", "Referral record"],
    "Documentation": ["Signed records", "Service dates", "Attachment inventory"],
    "Eligibility": [
        "Coverage dates",
        "Enrollment evidence",
        "Coordination of benefits",
    ],
    "Underpayment": ["Allowed amount", "Contract version", "Remittance adjustment"],
}


def evidence(c):
    reason = c["reason"]
    require(
        reason in CHECKS
        and c["state"] in ("Investigate", "Review", "Approved", "Filed", "Closed")
    )
    options = CHECKS[reason]
    result, votes = consensus(
        "Rank the first administrative evidence check for the reviewer.",
        dict(
            reason=reason,
            status=c["state"],
            has_reference=bool(c.get("proof")),
            has_posting=bool(c["paid"]),
        ),
        dict(first=options),
    )
    first = result["first"] if result else options[0]
    return dict(
        order=[first] + [v for v in options if v != first],
        votes=votes,
        method="Model majority" if result else "Reference checklist",
    )

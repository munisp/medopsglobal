"""Local multinomial naive Bayes triage. Only propose, never file."""

import math, re
from collections import Counter

examples = {
    "Eligibility": "inactive member not enrolled coverage terminated coordination benefits payer insurance eligibility invalid policy date of service",
    "Authorization": "authorization precertification absent auth expired prior approval referral missing exceeded visits limit",
    "Documentation": "medical records documentation incomplete missing notes unsigned plan certification chart report attachment",
    "Underpayment": "incorrect fee schedule allowed amount contract rate reduced partial reimbursement paid underpayment short payment",
}


def suggest(note, items):
    words = lambda v: re.findall("[a-z]{3,}", v.lower())
    counts = {k: Counter(words(v)) for k, v in examples.items()}
    for r in items:
        if r.get("verified_note"):
            counts[r["reason"]].update(words(r["verified_note"]))
    vocab = set().union(*counts.values())
    tokens = [k for k in words(note) if k in vocab]
    if not tokens:
        return "Unclear. Route for manual review."
    scores = {
        k: sum(math.log((1 + c[w]) / (sum(c.values()) + len(vocab))) for w in tokens)
        for k, c in counts.items()
    }
    top = sorted(scores, key=scores.get, reverse=True)
    if scores[top[0]] - scores[top[1]] < 0.3:
        return "Ambiguous. Route for manual review."
    return (
        top[0]
        + " • matching terms: "
        + ", ".join(sorted(set(tokens) & counts[top[0]].keys()))
    )

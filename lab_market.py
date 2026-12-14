"""Synthetic-only market stream. Each member has a stable provider, plan and chart."""

import hashlib, denial_model
import numpy as np
from cms_v28 import digest

SPECIALTIES = [
    "Physical therapy",
    "Rehabilitation",
    "Sports medicine",
    "Orthopedics",
    "Medicare Advantage",
    "Medicaid",
]
SIZES = {"Preview": (2000, 3), "Practice": (20000, 5), "Enterprise": (10000000, 10)}


def simulate(p):
    members, years = SIZES[p["size"]]
    rng = np.random.default_rng(p["seed"])
    # 10 encounters per year. Count and price columns use integer cents.
    interventions = np.random.default_rng(p["seed"] + 73)
    sums = np.zeros(21, dtype=np.int64)
    cells = np.zeros((600, 3), dtype=np.int64)
    benefits = np.random.default_rng(p["seed"] + 105)
    secondary = np.zeros((2, 2), dtype=np.int64)
    control = np.zeros(3, dtype=np.int64)
    shared = np.zeros((2, 4800), dtype=np.int64)
    predicted = np.zeros(4, dtype=np.int64)
    hist = np.zeros((2, 2400), dtype=np.int64)
    chain = hashlib.sha256()
    events = []
    audit = []
    for year in range(years):
        # Freeze training before generating the final year.
        if year == years - 1:
            groups = {j: shared[:, j * 8 : j * 8 + 8].T.tolist() for j in range(600)}
            shared_table = denial_model.table(groups)
            lookup = np.array(
                [
                    p if p is not None else -1
                    for j in range(600)
                    for p, n in shared_table[j]
                ]
            )
            eligibility_model = (secondary[1] + 1) / (secondary[0] + 2) >= 0.5
            eligibility_model &= secondary[0] > 0
            forecast = (hist[1] + 1) / (hist[0] + 2) >= 0.5
        for start in range(0, members, 50000):
            ids = np.arange(start, min(start + 50000, members), dtype=np.int32)
            payer = ids % 100
            provider = (ids * 37) % 25000
            specialty = np.where(
                payer >= 80, 5, np.where(payer >= 30, 4, (provider + ids // 100) % 4)
            )
            group = payer * 6 + specialty
            # 100 independent plan contracts. Each plan routes to one of five hubs.
            rate = 10000 + specialty * 2400 + (payer % 7) * 175
            batch = hashlib.sha256()
            for visit in range(10):
                draws = rng.integers(0, 10000, (6, len(ids)), dtype=np.int16)
                defect = draws[0] < p["defect_bps"]
                auth = draws[1] < (260 + specialty * 20)
                docs = draws[2] < (230 + payer % 10 * 6)
                fixed = (auth | docs) & (
                    interventions.integers(0, 100, len(ids), dtype=np.int16)
                    < p["correction_pct"]
                )
                auth &= ~fixed
                docs &= ~fixed
                risk = group * 4 + auth * 2 + docs
                # Separate pre-service eligibility event from the payer's private adjudication draw.
                base = p["surprise_bps"] + (payer % 5) * 2
                observed = None
                if p["eligibility_pct"]:
                    # Preserve marginal risk. A mismatch occurs on up to 25 per 10,000 visits.
                    mismatch_bps = min(25, p["surprise_bps"])
                    mismatch = (
                        benefits.integers(10000, size=len(ids), dtype=np.int16)
                        < mismatch_bps
                    )
                    observed = mismatch & (
                        benefits.integers(100, size=len(ids), dtype=np.int16)
                        < p["eligibility_pct"]
                    )
                    normal = (base * 10000 - mismatch_bps * 8000) / (
                        10000 - mismatch_bps
                    )
                    base = np.where(mismatch, 8000, np.rint(normal))
                denied = draws[3] < np.where(auth | docs, 9720, base)
                features = group * 8 + auth.astype(np.int32) + docs * 2
                if observed is not None:
                    features += observed * 4
                if year < years - 1:
                    shared[0] += np.bincount(features, minlength=4800)
                    shared[1] += np.bincount(features[denied], minlength=4800)
                    hist[0] += np.bincount(risk, minlength=2400)
                    hist[1] += np.bincount(risk[denied], minlength=2400)
                    if observed is not None:
                        clean = ~(auth | docs)
                        secondary[0] += np.bincount(observed[clean], minlength=2)
                        secondary[1] += np.bincount(
                            observed[clean & denied], minlength=2
                        )
                else:
                    probability = lookup[features]
                    candidate = probability >= 0.5
                    predicted += [
                        (candidate & denied).sum(),
                        (candidate & ~denied).sum(),
                        (~candidate & denied).sum(),
                        (probability < 0).sum(),
                    ]
                    pred = forecast[risk]
                    control += [
                        (pred & denied).sum(),
                        (pred & ~denied).sum(),
                        (~pred & denied).sum(),
                    ]
                    if observed is not None:
                        pred |= (~(auth | docs)) & eligibility_model[
                            observed.astype(np.int8)
                        ]
                    sums[6:9] += [
                        (pred & denied).sum(),
                        (pred & ~denied).sum(),
                        (~pred & denied).sum(),
                    ]
                allowed = rate + (draws[4].astype(np.int32) // 100) * 100
                appealed = denied & (draws[5] < p["appeal_bps"])
                paid = np.where(denied & ~appealed, 0, allowed)
                # Simulate matched deposit allocations separately from payer adjudication.
                posted = paid.copy()
                errors = (draws[0] < p["posting_bps"]) & (paid > 0)
                posted[errors] -= 1
                reviewed = defect | denied | errors | fixed
                low = ~(auth | docs | defect | fixed)
                if observed is not None:
                    reviewed |= observed
                    low &= ~observed
                auto = low & ~reviewed
                # Batch dates are logical, including interruptions before corrective review.
                due = 30 + (payer % 4) * 15
                delay = p["outage_days"] + np.where(defect, 3, 0)
                late = delay > due
                sums += np.array(
                    [
                        len(ids),
                        defect.sum(),
                        denied.sum(),
                        allowed.sum(),
                        paid.sum(),
                        posted.sum(),
                        0,
                        0,
                        0,
                        (posted != paid).sum(),
                        low.sum(),
                        auto.sum(),
                        late.sum(),
                        appealed.sum(),
                        auth.sum(),
                        docs.sum(),
                        reviewed.sum(),
                        (allowed - paid).sum(),
                        (denied & (auth | docs)).sum(),
                        (paid > 0).sum(),
                        fixed.sum(),
                    ],
                    dtype=np.int64,
                )
                cells[:, 0] += np.bincount(group, minlength=600)
                cells[:, 1] += np.bincount(group[denied], minlength=600)
                cells[:, 2] += np.bincount(group[defect], minlength=600)
                # Stable claim ID = year, visit, member. Bind contiguous ranges to the audit trail.
                record = [
                    year,
                    visit,
                    start,
                    len(ids),
                    int(allowed.sum()),
                    int(paid.sum()),
                    int(posted.sum()),
                ]
                batch.update(bytes.fromhex(digest(record)))
                for col in (allowed, paid, posted, defect, denied, late, auto):
                    batch.update(col)
                if year == years - 1 and start == 0:
                    for j in range(10):
                        i = visit * 10 + j
                        events.append(
                            dict(
                                features=dict(
                                    zip(
                                        denial_model.FLAGS,
                                        [
                                            bool(auth[i]),
                                            bool(docs[i]),
                                            bool(observed is not None and observed[i]),
                                        ],
                                    )
                                ),
                                risk=(
                                    float(probability[i])
                                    if probability[i] >= 0
                                    else None
                                ),
                                claim=f"SIM{year}-{visit}-{i}",
                                member=int(ids[i]),
                                payer=int(payer[i]),
                                hub=int(payer[i] % 5),
                                provider=int(provider[i]),
                                organization=int(provider[i] // 25),
                                specialty=SPECIALTIES[specialty[i]],
                                allowed=int(allowed[i]),
                                paid=int(paid[i]),
                                defect=bool(defect[i]),
                                denied=bool(denied[i]),
                                late=bool(late[i]),
                            )
                        )
            entry = dict(
                year=year,
                first=start,
                members=len(ids),
                visits=10,
                hash=batch.hexdigest(),
            )
            audit.append(entry)
            chain.update(bytes.fromhex(digest(entry)))
    (
        n,
        bad,
        den,
        billed,
        paid,
        posted,
        tp,
        fp,
        fn,
        err,
        eligible,
        automatic,
        late,
        appeals,
        auth,
        docs,
        reviewed,
        unpaid,
        preventable,
        payments,
        fixed,
    ) = map(int, sums)
    if n != members * years * 10 or n != int(cells[:, 0].sum()):
        raise ValueError("market cardinality")

    def rollup(values, names):
        return [
            dict(name=name, claims=int(a), denied=int(b), rejected=int(c))
            for name, (a, b, c) in zip(names, values)
        ]

    market = dict(
        audit=audit,
        members=members,
        years=years,
        claims=n,
        providers=min(members, 25000),
        organizations=int(
            len(set((np.arange(min(members, 25000)) * 37 % 25000 // 25).tolist()))
        ),
        payers=100,
        medicare_plans=50,
        medicaid_programs=20,
        clearinghouses=5,
        claim_chain=chain.hexdigest(),
        specialties=rollup(cells.reshape(100, 6, 3).sum(axis=0), SPECIALTIES),
        plans=rollup(
            cells.reshape(100, 6, 3).sum(axis=1), [f"Plan {i:02d}" for i in range(100)]
        ),
    )
    payer = dict(
        shadow=dict(
            **denial_model.metrics(*map(int, predicted[:3]), members * 10),
            abstained=int(predicted[3]),
            version=digest(shared_table),
        ),
        comparison=dict(
            tp=int(control[0]),
            fp=int(control[1]),
            fn=int(control[2]),
            eligibility_pct=p["eligibility_pct"],
            prior_year_counts=secondary.tolist(),
        ),
        corrected=fixed,
        preventable=preventable,
        payments=payments,
        denied=den,
        successful_appeals=appeals,
        authorization_flags=auth,
        documentation_flags=docs,
        rejected=bad,
        late=late,
        reviewed=reviewed,
        eligible=eligible,
        automated=automatic,
        allowed_cents=billed,
        paid_cents=paid,
        posted_cents=posted,
        unpaid_cents=unpaid,
        posting_errors=err,
        validation_claims=members * 10,
        tp=tp,
        fp=fp,
        fn=fn,
    )
    return market, payer, events


def commercial(p):
    """Monthly sales pipeline, implementation queue, churn and contribution, in dollars."""
    rng = np.random.default_rng(p["seed"] + 240)
    paths = p["paths"]
    active = np.full(paths, p["customers"], dtype=np.int64)
    waiting = np.zeros_like(active)
    cash = np.full_like(active, p["capital"])
    floor = cash.copy()
    tickets = np.zeros_like(active)
    support = np.random.default_rng(p["seed"] + 832)
    first = np.zeros_like(active)
    breakeven = np.zeros_like(active)
    revenue = np.zeros_like(active)
    timeline = []

    def bands(v):
        return [int(i) for i in np.quantile(v, [0.1, 0.5, 0.9])]

    for month in range(1, p["months"] + 1):
        wins = rng.binomial(p["leads"], p["win_bps"] / 10000, paths)
        lost = rng.binomial(active, p["churn_bps"] / 10000)
        waiting += wins
        onboarded = np.minimum(waiting, p["slots"])
        waiting -= onboarded
        active += onboarded - lost
        revenue = active * p["price"]
        staff = (active + p["accounts_per_staff"] - 1) // p["accounts_per_staff"]
        # Account staff clear 48 support requests each month. New accounts add four.
        tickets += support.poisson(active * 3) + 4 * onboarded
        tickets = np.maximum(0, tickets - staff * 48)
        cost = (
            p["fixed"]
            + active * (p["cloud"] + p["inference"])
            + staff * p["salary"]
            + wins * p["cac"]
            + onboarded * p["setup"]
        )
        margin = revenue - cost
        breakeven[(breakeven == 0) & (margin >= 0)] = month
        cash += margin
        floor = np.minimum(floor, cash)
        first[(first == 0) & (revenue >= 1000000)] = month
        timeline.append(
            dict(
                month=month,
                new_sales=bands(wins),
                lost=bands(lost),
                activated=bands(onboarded),
                support_backlog=bands(tickets),
                mrr=bands(revenue),
                customers=bands(active),
                profit=bands(margin),
                gross=bands(
                    revenue
                    - active * (p["cloud"] + p["inference"])
                    - staff * p["salary"]
                ),
                cash=bands(cash),
                waiting=bands(waiting),
                staff=bands(staff),
                target_pct=round(float((revenue >= 1000000).mean()) * 100, 2),
            )
        )
    return dict(
        paths=paths,
        first_profitable_month=(
            bands(breakeven[breakeven > 0]) if breakeven.any() else None
        ),
        monthly=timeline,
        ever_pct=round(float((first > 0).mean()) * 100, 2),
        first_month_if_hit=bands(first[first > 0]) if first.any() else None,
        capital_shortfall_pct=round(float((floor < 0).mean()) * 100, 2),
        peak_funding=bands(p["capital"] - floor),
        profitable_pct=round(float((margin >= 0).mean()) * 100, 2),
    )

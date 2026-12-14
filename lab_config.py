from common import require
from lab_market import SIZES

# default, min and max. Dollar amounts are monthly unless specified.
FIELDS = dict(
    staff=(6, 0, 500),
    proposal_bps=(400, -10000, 10000),
    pursuit_cost=(1200, 0, 1000000),
    inflow=(110, 0, 50000),
    lag=(22, 0, 90),
    virtual_users=(5000, 5000, 20000),
    seed=(73, 1, 2147483647),
    eligibility_pct=(0, 0, 100),
    correction_pct=(0, 0, 100),
    defect_bps=(120, 0, 10000),
    surprise_bps=(26, 0, 9000),
    posting_bps=(0, 0, 10000),
    appeal_bps=(5400, 0, 10000),
    outage_days=(0, 0, 120),
    support_pct=(100, 0, 100),
    core_down=(180, 0, 2592000),
    analytics_down=(900, 0, 2592000),
    backup_seconds=(120, 1, 86400),
    restore_seconds=(900, 1, 86400),
    paths=(10000, 100, 10000),
    months=(36, 1, 60),
    capital=(1500000, 0, 100000000),
    customers=(5, 0, 10000),
    price=(5000, 1, 100000),
    leads=(60, 0, 10000),
    win_bps=(1400, 0, 10000),
    churn_bps=(180, 0, 10000),
    slots=(10, 0, 1000),
    fixed=(90000, 0, 10000000),
    accounts_per_staff=(12, 1, 1000),
    salary=(9000, 0, 100000),
    cloud=(250, 0, 100000),
    inference=(75, 0, 100000),
    cac=(8000, 0, 1000000),
    setup=(2500, 0, 1000000),
)
PRESETS = {
    "Baseline": {},
    "Preflight review": dict(correction_pct=60),
    "Eligibility screening": dict(correction_pct=60, eligibility_pct=100),
    "Payer disruption": dict(
        outage_days=41, defect_bps=500, posting_bps=15, surprise_bps=230
    ),
    "Evidence loss": dict(support_pct=0),
    "Recovery delay": dict(
        backup_seconds=720, restore_seconds=2400, analytics_down=2800, core_down=700
    ),
    "Sales slowdown": dict(win_bps=650, churn_bps=350, slots=5),
    "Cash stress": dict(
        capital=200000, win_bps=700, churn_bps=450, setup=8000, cac=16000, slots=3
    ),
    "Expansion": dict(leads=100, slots=18, win_bps=1750),
}


def parameters(raw, web=False):
    require(type(raw) is dict and set(raw) <= set(FIELDS) | {"size"})
    p = {k: raw.get(k, v[0]) for k, v in FIELDS.items()}
    require(
        all(type(x) is int and FIELDS[k][1] <= x <= FIELDS[k][2] for k, x in p.items())
    )
    size = raw.get("size", "Preview")
    require(size in SIZES and (not web or size != "Enterprise"))
    return dict(p, size=size)

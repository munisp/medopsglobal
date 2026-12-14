"""Fictitious rehearsal packets."""

from pathlib import Path
import json
import transitions


def examples():
    from risk_preview import example

    rate = json.loads(
        Path(__file__).with_name("web").joinpath("revenue-example.json").read_text()
    )["rates"]
    return {
        "Encounter": dict(
            payment_year=2027,
            encounters=[dict(id="V1", member="A", service="2026-05-20", mode="video")],
            rows=[
                dict(
                    id="F1",
                    source="encounter",
                    member="A",
                    service="2026-05-20",
                    encounter="V1",
                    documented=True,
                ),
                dict(
                    id="F2", source="chart", member="B", encounter=None, switched=False
                ),
            ],
        ),
        "Authorization": dict(
            scope="non-drug",
            applicable=True,
            priority="expedited",
            received="2027-01-01T12:00:00Z",
            deadline="2027-01-04T12:00:00Z",
            as_of="2027-01-02T12:00:00Z",
            bundle=dict(
                resourceType="Bundle",
                type="collection",
                entry=[
                    dict(resource=x)
                    for x in [
                        dict(
                            resourceType="Claim",
                            id="C",
                            status="active",
                            use="preauthorization",
                            patient=dict(reference="Patient/P"),
                            insurance=[dict(coverage=dict(reference="Coverage/I"))],
                            item=[
                                dict(
                                    productOrService=dict(coding=[dict(code="example")])
                                )
                            ],
                        ),
                        dict(resourceType="Patient", id="P"),
                        dict(
                            resourceType="Coverage",
                            id="I",
                            beneficiary=dict(reference="Patient/P"),
                        ),
                    ]
                ],
            ),
        ),
        "Audit": example(8),
        "Migration": dict(
            source="Sample",
            units="USD cents",
            as_of="2026-02-11",
            rates=rate,
            mapping={k: k for k in transitions.columns},
            csv=",".join(transitions.columns)
            + "\nT0,1,Site0,Plan0,2026-01-01,SIM0,1,20000,9000,1000,0\n",
            control=dict(
                encounters=1,
                lines=1,
                charge=20000,
                paid=9000,
                responsibility=1000,
                other=0,
            ),
        ),
        "Medicaid": dict(
            state="MD",
            max_age=30,
            as_of="2027-01-01",
            rows=[
                dict(
                    id="R1",
                    status="active",
                    verified="2027-01-01",
                    through="2027-01-31",
                    requires_review=True,
                    exception_checked=False,
                ),
                dict(id="R2", status="unknown"),
            ],
        ),
        "Integrity": dict(
            rows=[
                dict(id=i, line="L1", payer="A", expected=15000, cents=10000, remit="R")
                for i in ("P1", "P2")
            ]
        ),
        "Governance": dict(
            model="a" * 64,
            rows=[
                dict(id="R1", group="A", candidate=3000, baseline=6000, actual=True),
                dict(id="R2", group="B", candidate=9000, baseline=6000, actual=True),
            ],
        ),
        "Budget": dict(
            annual_cents=1000000,
            elapsed_months=6,
            rows=[
                dict(
                    id="Dept1", allocation=600000, spent=320000, future_commitments=5000
                ),
                dict(id="Dept2", allocation=400000, spent=170000, future_commitments=0),
            ],
        ),
        "Agency": dict(
            rows=[
                dict(
                    id="Region1",
                    opening=12,
                    received=18,
                    resolved=16,
                    closing=14,
                    overdue=1,
                    paid_cents=80000,
                )
            ]
        ),
        "Partner": dict(
            brand="Example Health",
            accent="#006770",
            start="2026-01-01",
            until="2028-01-01",
            seats=15,
            seat_cents=7900,
        ),
    }

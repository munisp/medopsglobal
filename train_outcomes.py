"""Offline CPU trainer. Inputs are first-observation snapshots with 90-day follow-up."""

from recovery_models import *
import argparse, random


def synthetic():
    rng = random.Random(431)
    for i in range(1500):
        day = dt.date(2022, 1, 1) + dt.timedelta(days=i)
        stage = rng.choice(STAGES)
        success = rng.random() < (0.85 if stage in STAGES[2:] else 0.18)
        yield dict(
            case=str(i),
            snapshot=str(day),
            due=str(day + dt.timedelta(days=rng.randrange(1, 50))),
            amount=rng.randrange(10, 300) * 100,
            paid=0,
            reason=rng.choice(REASONS),
            state=stage,
            specialty=rng.choice(SPECIALTIES),
            recovered90_bps=(9200 if stage == "Filed" else 5200) if success else 0,
            days_next=(
                (rng.randint(2, 9) if stage in STAGES[2:] else rng.randint(32, 70))
                if success
                else None
            ),
        )


def train(rows, tenant, through, fixture=False):
    import torch

    torch.set_num_threads(1)
    torch.manual_seed(32)
    data = []
    seen = set()
    for r in rows:
        t = dt.date.fromisoformat(r["snapshot"])
        require(t + dt.timedelta(days=90) <= through and r["case"] not in seen)
        seen.add(r["case"])
        bps = r["recovered90_bps"]
        days = r["days_next"]
        require(
            type(bps) == int
            and 0 <= bps <= 10000
            and (
                (bps == 0 and days is None)
                or (bps > 0 and type(days) == int and 1 <= days <= 90)
            )
        )
        data.append(
            (t, features(r, t), [float(bps > 0), bps / 10000, (days or 0) / 90])
        )
    require(len(data) >= 500)
    data.sort(key=lambda r: r[0])
    split = data[int(0.8 * len(data))][0]

    def pack(d):
        x = torch.tensor([r[1] for r in d], dtype=torch.float32)
        y = torch.tensor([r[2] for r in d], dtype=torch.float32)
        require(len(d) >= 100 and 20 <= y[:, 0].sum() <= len(d) - 20)
        return x, y

    x, y = pack([r for r in data if r[0] + dt.timedelta(days=90) < split])
    a, b = pack([r for r in data if r[0] >= split])
    nn = torch.nn
    net = nn.Sequential(
        nn.Linear(x.shape[1], 24),
        nn.ReLU(),
        nn.Linear(24, 12),
        nn.ReLU(),
        nn.Linear(12, 3),
        nn.Sigmoid(),
    )
    opt = torch.optim.Adam(net.parameters(), lr=0.012, weight_decay=0.0002)
    for epoch in range(150):
        for ids in torch.randperm(len(x)).split(512):
            q = net(x[ids])
            z = y[ids]
            loss = (
                nn.functional.binary_cross_entropy(q[:, 0], z[:, 0])
                + ((q[:, 1] - z[:, 1]) ** 2).mean()
                + (((q[:, 2] - z[:, 2]) ** 2) * z[:, 0]).mean()
            )
            opt.zero_grad()
            loss.backward()
            opt.step()
    result = net(a).detach()
    baseline = y.mean(dim=0)
    baseline[2] = y[y[:, 0] > 0, 2].median()

    def metrics(pred):
        d = (pred - b).abs()
        return [
            round(float((d[:, 0] ** 2).mean()), 5),
            round(float(d[:, 1].mean()), 5),
            round(float(d[b[:, 0] > 0, 2].mean() * 90), 3),
        ]

    test, ref = metrics(result), metrics(baseline)
    layers = [
        dict(weight=m.weight.detach().tolist(), bias=m.bias.detach().tolist())
        for m in net
        if isinstance(m, nn.Linear)
    ]
    model = dict(
        kind="recovery-v1",
        tenant=tenant,
        synthetic=fixture,
        through=str(through),
        expires=str(through + dt.timedelta(days=90)),
        train=len(x),
        holdout=len(a),
        split=str(split),
        scores=test,
        baseline=ref,
        approved_for_evaluation=all(i < j for i, j in zip(test, ref)),
        layers=layers,
    )
    require(
        max(
            abs(i - j)
            for i, j in zip(predict(model, a[0].tolist()), result[0].tolist())
        )
        < 1e-5
    )
    return model


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--tenant", required=True)
    p.add_argument("--through", type=dt.date.fromisoformat, required=True)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--data", type=Path)
    g.add_argument("--synthetic", action="store_true")
    args = p.parse_args()
    rows = (
        synthetic()
        if args.synthetic
        else (json.loads(line) for line in args.data.open())
    )
    model = train(rows, args.tenant, args.through, args.synthetic)
    os.umask(0o077)
    with args.out.open("x") as f:
        json.dump(model, f, allow_nan=False)
    print(json.dumps({k: v for k, v in model.items() if k not in ("layers", "tenant")}))

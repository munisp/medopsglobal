"""Offline, synthetic-only model comparison. No inference endpoint or automatic promotion."""

import os, json, argparse
from pathlib import Path
import numpy as np, torch
from torch import nn
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.isotonic import IsotonicRegression
from pop_data import read, CODES, emit
from common import require


def inputs(path):
    features = []
    labels = []
    for r in read(path):
        context = r["context"]
        m = r["member"]
        x = []
        for k in CODES:
            x.append(
                [int(k in h["categories"]) for h in context["history"]]
                + [
                    int(k in m["current"]),
                    sum(
                        s["target"] == k and s["direction"] == "support"
                        for s in context["signals"]
                    ),
                    context["visits"] / 12,
                    context["months"] / 12,
                    int(context["stratum"] == "85plus"),
                ]
            )
        features.append(x)
        labels.append([int(k in r["validated"]) for k in CODES])
    a = torch.tensor(features, dtype=torch.float32)
    return a, torch.tensor(labels, dtype=torch.float32), a[:, :, 2:4].sum(2) == 0


class GraphHistory(nn.Module):
    def __init__(self, model):
        super().__init__()
        edge = model["edges"]

        def prob(i, j):
            a, n = edge.get("HCC." + i, {}).get(j, (0, 1))
            return a / n

        w = torch.tensor([[prob(i, j) for i in CODES] for j in CODES])
        self.register_buffer("neighbors", w / w.sum(1, keepdim=True).clamp_min(0.001))
        self.embed = nn.Linear(2, 8)
        self.time = nn.TransformerEncoderLayer(8, 2, 16, 0, batch_first=True)
        self.head = nn.Sequential(
            nn.Linear(8 + 4 + 8 + 8, 20), nn.ReLU(), nn.Linear(20, 1)
        )

    def forward(self, x):
        n, k, _ = x.shape
        trajectory = x[:, :, :4].reshape(-1, 4, 1)
        positions = (
            torch.arange(4, dtype=x.dtype).view(1, 4, 1).expand_as(trajectory) / 3
        )
        history = self.time(self.embed(torch.cat([trajectory, positions], 2)))[
            :, -1
        ].reshape(n, k, 8)
        local = torch.cat([history, x[:, :, 4:]], 2)
        return self.head(
            torch.cat(
                [local, self.neighbors @ history, torch.eye(k).expand(n, k, k)], 2
            )
        ).squeeze(-1)


def compare(folder):
    data = json.loads((folder / "packet.json").read_bytes())
    require(data["synthetic"] is True and data["model"]["codes"] == CODES)
    torch.set_num_threads(2)
    torch.manual_seed(221)
    train, cal, test = [
        inputs(folder / (name + ".jsonl"))
        for name in ("train", "calibration", "holdout")
    ]
    model = GraphHistory(data["model"])
    opt = torch.optim.Adam(model.parameters(), lr=0.008)
    a, y, mask = train
    for epoch in range(5):
        for ix in torch.randperm(len(a)).split(256):
            opt.zero_grad()
            loss = nn.functional.binary_cross_entropy_with_logits(
                model(a[ix])[mask[ix]], y[ix][mask[ix]]
            )
            loss.backward()
            opt.step()
    model.eval()

    def flat(x):
        return torch.cat([x, model.neighbors @ x, torch.eye(8).expand(len(x), 8, 8)], 2)

    tree = HistGradientBoostingClassifier(
        max_iter=50, max_leaf_nodes=12, early_stopping=False, random_state=123
    )
    tree.fit(flat(a)[mask].numpy(), y[mask].numpy())
    result = {}
    for name, fn in [
        ("graph_transformer", lambda x, m: model(x)[m].sigmoid().numpy()),
        ("gradient_boost", lambda x, m: tree.predict_proba(flat(x)[m].numpy())[:, 1]),
    ]:
        with torch.no_grad():
            c, v, b = cal
            correct = IsotonicRegression(out_of_bounds="clip").fit(
                fn(c, b), v[b].numpy()
            )
            x, target, m = test
            truth = target[m].numpy()
            p = correct.predict(fn(x, m))
            result[name] = dict(
                pairs=len(p),
                brier=float(brier_score_loss(truth, p)),
                average_precision=float(average_precision_score(truth, p)),
                top_decile=float(truth[np.argsort(-p)[: len(p) // 10]].mean()),
            )
            # Exact grouped Shapley contributions to one score vs a zero-feature reference.
            sample = x[:1]
            index = (m[:1].nonzero()[0, 1]).item()
            groups = [[0, 1, 2, 3], [4], [5, 6, 7]]
            scenarios = sample.repeat(8, 1, 1)
            for subset in range(8):
                for j, cols in enumerate(groups):
                    if not subset & 1 << j:
                        scenarios[subset, :, cols] = 0
            select = torch.zeros((8, 8), dtype=torch.bool)
            select[:, index] = True
            probs = correct.predict(fn(scenarios, select))
            contrib = [
                sum(
                    (probs[s | 1 << j] - probs[s]) / [3, 6, 3][s.bit_count()]
                    for s in range(8)
                    if not s & 1 << j
                )
                for j in range(3)
            ]
            require(abs(sum(contrib) + probs[0] - probs[7]) < 0.00001)
            result[name]["illustrative_attribution"] = dict(
                zip(["history", "signals", "utilization_age"], map(float, contrib))
            )
    return dict(synthetic=True, mode="offline evaluation only", models=result)


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--mlflow", action="store_true")
    args = p.parse_args()
    result = compare(args.folder)
    emit(args.folder / "challengers.json", result)
    if args.mlflow:
        import mlflow

        with mlflow.start_run(run_name="synthetic-population-challenge"):
            for name, v in result["models"].items():
                mlflow.log_metrics(
                    {name + "_" + k: x for k, x in v.items() if isinstance(x, float)}
                )
    print(json.dumps(result))

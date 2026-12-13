"""Optional local contextual teacher. Only the compact student's shadow scores reach MedOps."""

import json, re, sys
from pathlib import Path
from common import require
from cms_v28 import digest
from iq_validation import samples, evaluate, eligible, extract


def tokens(span, pages):
    page = pages[span["page"] - 1]
    start = span["offset"]
    end = start + span["length"]
    before = re.findall(r"\w+|[^\w\s]", page[max(0, start - 400) : start].casefold())[
        -30:
    ]
    after = re.findall(r"\w+|[^\w\s]", page[end : end + 400].casefold())[:30]
    words = [span["section"], span["code"], *before, "<candidate>", *after]
    ids = [1] + [2 + int(digest(w)[:8], 16) % 8190 for w in words]
    return ids + [0] * (64 - len(ids))


def train(records, lib):
    import torch
    from torch import nn

    validated = list(samples(records, lib))
    inputs = []
    labels = []
    for row, (split, _, pairs, _, _) in zip(records, validated):
        if split != "train":
            continue
        pages = row["body"].split("\f")
        inputs.extend(
            tokens(s, pages) for s in extract(row["body"], lib) if eligible(s)
        )
        labels.extend(y for _, y in pairs)
    require(len(labels) == len(inputs) and set(labels) == {0, 1})
    torch.manual_seed(17)
    torch.set_num_threads(2)

    class Context(nn.Module):
        def __init__(self):
            super().__init__()
            self.emb = nn.Embedding(8192, 48, padding_idx=0)
            self.pos = nn.Embedding(64, 48)
            self.encoder = nn.TransformerEncoder(
                nn.TransformerEncoderLayer(48, 4, 96, batch_first=True),
                2,
                enable_nested_tensor=False,
            )
            self.out = nn.Linear(48, 1)

        def forward(self, x):
            h = self.emb(x) + self.pos(torch.arange(64))
            return self.out(
                self.encoder(h, src_key_padding_mask=x.eq(0))[:, 0]
            ).flatten()

    net = Context()
    optimizer = torch.optim.AdamW(net.parameters(), lr=0.002)
    X = torch.tensor(inputs)
    y = torch.tensor(labels, dtype=torch.float32)
    for _ in range(8):
        for ix in torch.randperm(len(y)).split(32):
            optimizer.zero_grad()
            loss = nn.functional.binary_cross_entropy_with_logits(net(X[ix]), y[ix])
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            optimizer.step()
    net.eval()
    with torch.no_grad():
        probs = torch.cat([net(batch).sigmoid() for batch in X.split(64)]).tolist()
    report = evaluate(records, lib, teacher=probs)
    report["training"] = dict(
        method="context-transformer-distillation-v1",
        examples=len(y),
        teacher_weight=0.25,
        torch=str(torch.__version__),
    )
    report["comparison"] = evaluate(records, lib)["metrics"]
    return report


if __name__ == "__main__":
    records, lib = [json.loads(Path(p).read_bytes()) for p in sys.argv[1:]]
    print(json.dumps(train(records, lib), allow_nan=False))

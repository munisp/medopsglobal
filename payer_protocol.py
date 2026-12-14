"""Create the unsigned, aggregate-only retrospective intake request for independent approval."""

import argparse, datetime as dt, json, os
from pathlib import Path
from common import require
from cms_v28 import digest
import iq_bridge, payer_study


def manifest(scope, issued, expires):
    require(issued < expires <= issued + dt.timedelta(days=90))
    return dict(
        kind="payer-study-intake-v1",
        study=digest(scope),
        scope=scope,
        issued=str(issued),
        expires=str(expires),
    )


def verify(scope, packet, t):
    value = iq_bridge.signed(packet)
    start, end = dt.date.fromisoformat(value["issued"]), dt.date.fromisoformat(
        value["expires"]
    )
    require(start <= t < end and scope["image"] == os.environ["IMAGE"])
    require(digest(value) == digest(manifest(scope, start, end)))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for field in ("tenant", "product", "target", "protocol", "cohort", "expires"):
        cli.add_argument(field)
    args = vars(cli.parse_args())
    args["cohort"] = json.loads(Path(args["cohort"]).read_bytes())
    t = dt.datetime.now(dt.timezone.utc).date()
    require(os.environ["IMAGE"])
    scope = payer_study.freeze(args, "preparation", t, args["tenant"], False)["scope"]
    print(
        json.dumps(
            manifest(scope, t, dt.date.fromisoformat(args["expires"])), sort_keys=True
        )
    )

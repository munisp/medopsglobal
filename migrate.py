"""Controlled schema upgrade/verification entry point. Never drops application data."""

import json, sys
import main, schema


def run(action):
    with main.db() as q:
        if action == "upgrade":
            schema.backfill(q)
        elif action != "verify":
            raise ValueError("Choose upgrade or verify")
        if not schema.current(q):
            raise RuntimeError("Schema verification failed")
        rows = q("SELECT version,name,applied FROM schema_migrations ORDER BY version").fetchall()
        return {"schema_current": True, "storage_mode": "normalized" if schema.normalized() else "legacy", "migrations": [{"version": r[0], "name": r[1], "applied": r[2]} for r in rows]}


if __name__ == "__main__":
    print(json.dumps(run(sys.argv[1] if len(sys.argv) > 1 else "verify"), indent=2))

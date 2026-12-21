#!/usr/bin/env python3
"""Stage a PostgreSQL restore drill for review.

The restore verifier is a Job, and a Job runs once. Its name and the name of
the ConfigMap holding its script carry the digest of that script, so Flux
creates a new Job only when the script changes. This writes the drill's date
into the script and renames both objects to the new digest. Nothing touches
the cluster: the drill runs when the change is merged and Flux applies it.

    restore_drill.py                  stage a drill dated today (UTC)
    restore_drill.py --date 2027-03-01
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date, datetime, timezone
from hashlib import sha256
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = ROOT / "infrastructure/gitops/apps/postgres-backup/restore-verification.yaml"
PREFIX = "postgres-backup-restore-verification-v1-"
SCRIPT_KEY = "verify-restore.sh"
SHEBANG = re.compile(r"^(?P<indent>[ ]+)#!/usr/bin/env bash\n", re.M)
DRILL = re.compile(
    r"^(?P<indent>[ ]+)# Restore drill: (?P<date>\d{4}-\d{2}-\d{2})\n", re.M
)


class DrillError(Exception):
    """The manifest cannot be staged as it stands."""


def script_digest(text: str) -> str:
    """The digest of the verifier script as the cluster will see it."""
    configs = [
        doc
        for doc in yaml.safe_load_all(text)
        if doc and doc.get("kind") == "ConfigMap" and SCRIPT_KEY in doc.get("data", {})
    ]
    if len(configs) != 1:
        raise DrillError(
            f"expected one ConfigMap holding {SCRIPT_KEY}, found {len(configs)}"
        )
    return sha256(configs[0]["data"][SCRIPT_KEY].encode()).hexdigest()


def stage(text: str, drill_date: str) -> tuple[str, str, str]:
    """Return the manifest staged for `drill_date`, and the old and new Job names."""
    old = script_digest(text)
    old_name = PREFIX + old[:12]
    if old_name not in text or f"sha256:{old}" not in text:
        raise DrillError(
            "the names in the manifest do not match its script's digest; "
            "fix that by hand before staging a drill"
        )

    existing = DRILL.search(text)
    if existing:
        if existing["date"] == drill_date:
            raise DrillError(f"a drill dated {drill_date} is already staged")
        line = f"{existing['indent']}# Restore drill: {drill_date}\n"
        text = text[: existing.start()] + line + text[existing.end() :]
    else:
        shebang = SHEBANG.search(text)
        if not shebang:
            raise DrillError(
                "the script has no '#!/usr/bin/env bash' line to anchor on"
            )
        line = f"{shebang['indent']}# Restore drill: {drill_date}\n"
        text = text[: shebang.end()] + line + text[shebang.end() :]

    new = script_digest(text)
    text = text.replace(old_name, PREFIX + new[:12]).replace(
        f"sha256:{old}", f"sha256:{new}"
    )
    return text, old_name, PREFIX + new[:12]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--date",
        default=datetime.now(timezone.utc).date().isoformat(),
        help="the drill's date, YYYY-MM-DD (default: today, UTC)",
    )
    parser.add_argument("--file", type=Path, default=MANIFEST, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    try:
        date.fromisoformat(args.date)
    except ValueError:
        print(f"ERROR: {args.date!r} is not a date in YYYY-MM-DD form", file=sys.stderr)
        return 2

    try:
        staged, old_name, new_name = stage(args.file.read_text(), args.date)
    except DrillError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1

    args.file.write_text(staged)
    print(f"Staged a restore drill dated {args.date}.")
    print(f"  replaces: {old_name}")
    print(f"  creates:  {new_name}")
    print(
        "Nothing has run. The Job runs once the change is merged and Flux applies it."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

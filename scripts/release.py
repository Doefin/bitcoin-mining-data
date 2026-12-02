"""Tag a release for the latest difficulty adjustment, once.

    python scripts/release.py          # in CI, with GH_TOKEN set

Each adjustment gets one release, named after the period it starts. Its tag
points at the first commit whose files include that period. If Zenodo is connected
to the repository, each release also receives a DOI.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    rows = json.loads((ROOT / "data" / "difficulty-adjustments.json").read_text())["rows"]
    latest = rows[-1]
    tag = f"epoch-{latest['epoch']}"
    exists = subprocess.run(["gh", "release", "view", tag], cwd=ROOT, capture_output=True).returncode == 0
    if exists:
        print(f"{tag} is already released.")
        return
    started = datetime.strptime(latest["start_time"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    when = f"{started.day} {started:%B %Y}"
    title = f"Epoch {latest['epoch']}: difficulty {latest['change_pct']:+.2f}% at block {latest['start_height']:,}"
    notes = "\n".join([
        f"Bitcoin's difficulty adjusted at block {latest['start_height']:,} on {when}, "
        f"to {latest['difficulty'] / 1e12:,.2f}T ({latest['change_pct']:+.2f}%).",
        "",
        f"The files in this release run from the genesis block to block {latest['end_height']:,}. "
        "Cite this release to refer to exactly these data.",
    ])
    subprocess.run(["gh", "release", "create", tag, "--title", title, "--notes", notes, "--latest"], cwd=ROOT, check=True)
    print(f"Released {tag}.")
    # Tell the workflow, so it can send the new release to Zenodo.
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            out.write(f"released={tag}\n")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)

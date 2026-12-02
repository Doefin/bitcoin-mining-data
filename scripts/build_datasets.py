"""Build the published datasets from verified block headers.

    python scripts/build_datasets.py

Reads .cache/headers.bin (re-verifying it), writes data/*.csv, data/*.json and
data/manifest.json. Every value is computed from the headers alone, so the files can
be rebuilt by anyone from the Bitcoin network.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import chain
from sync_headers import CACHE

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def day(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


def rnd(value: float | None, places: int) -> float | None:
    return None if value is None else round(value, places)


def hs(value: float | None) -> float | None:
    """Hashes per second to 7 significant figures. Early hashrates are too small for
    EH/s, and today's exceed a 64-bit integer, so a float is the portable choice."""
    return None if value is None else float(f"{value:.7g}")


def difficulty_adjustments(headers: list[chain.Header], chainwork: list[int]) -> list[dict]:
    """One row per difficulty period (epoch). The last row is the period in progress."""
    tip = len(headers) - 1
    rows = []
    for epoch in range(tip // chain.INTERVAL + 1):
        start = epoch * chain.INTERVAL
        end = min(start + chain.INTERVAL - 1, tip)
        complete = end == start + chain.INTERVAL - 1
        first, last = headers[start], headers[end]
        previous_bits = headers[start - 1].bits if start else None
        diff = chain.difficulty(first.bits)
        prev_diff = chain.difficulty(previous_bits) if previous_bits else None
        # Seconds the period took: from the last block of the previous period to the last
        # block of this one (2,016 intervals). For epoch 0, from the genesis block.
        anchor = headers[start - 1].time if start else headers[0].time
        intervals = end - start + (1 if start else 0)
        seconds = last.time - anchor
        rows.append({
            "epoch": epoch,
            "start_height": start,
            "start_time": iso(first.time),
            "start_hash": first.hash_hex,
            "bits": f"{first.bits:08x}",
            "difficulty": diff,
            "change_pct": rnd((diff / prev_diff - 1) * 100, 4) if prev_diff else None,
            "end_height": end,
            "end_time": iso(last.time),
            "complete": complete,
            "blocks": end - start + 1,
            "duration_seconds": seconds,
            "mean_block_interval_seconds": rnd(seconds / intervals, 2) if intervals else None,
            "hashrate_hs": hs(chain.network_hashps(headers, chainwork, end, end - start + 1)) if start else None,
        })
    return rows


def hashrate_daily(headers: list[chain.Header], chainwork: list[int]) -> list[dict]:
    """One row per UTC day, read at the last block whose timestamp falls on that day."""
    last_of_day: dict[str, int] = {}
    count: dict[str, int] = {}
    for height, header in enumerate(headers):
        key = day(header.time)
        last_of_day[key] = height  # block timestamps are not strictly increasing; keep the highest height
        count[key] = count.get(key, 0) + 1
    rows = []
    for key in sorted(last_of_day):
        height = last_of_day[key]
        h144 = chain.network_hashps(headers, chainwork, height, 144)
        h2016 = chain.network_hashps(headers, chainwork, height, 2016)
        rows.append({
            "date": key,
            "height": height,
            "blocks": count[key],
            "difficulty": chain.difficulty(headers[height].bits),
            "hashrate_144_hs": hs(h144),
            "hashrate_2016_hs": hs(h2016),
        })
    return rows


def write(name: str, rows: list[dict], meta: dict) -> dict:
    DATA.mkdir(exist_ok=True)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: ("" if v is None else str(v).lower() if isinstance(v, bool) else v) for k, v in row.items()})
    csv_bytes = buffer.getvalue().encode()
    # One row per line: still a single JSON object, but a daily change shows as a
    # readable diff instead of one rewritten megabyte-long line.
    head = json.dumps(meta, separators=(",", ":"))[:-1]
    body = ",\n".join(json.dumps(row, separators=(",", ":")) for row in rows)
    json_bytes = f'{head},"rows":[\n{body}\n]}}\n'.encode()
    (DATA / f"{name}.csv").write_bytes(csv_bytes)
    (DATA / f"{name}.json").write_bytes(json_bytes)
    return {
        "rows": len(rows),
        "files": {
            f"{name}.csv": {"bytes": len(csv_bytes), "sha256": hashlib.sha256(csv_bytes).hexdigest()},
            f"{name}.json": {"bytes": len(json_bytes), "sha256": hashlib.sha256(json_bytes).hexdigest()},
        },
    }


def main() -> None:
    headers = chain.load(CACHE)
    if not headers:
        sys.exit("No headers. Run scripts/sync_headers.py first.")
    chainwork = chain.chainwork_list(headers)
    tip = len(headers) - 1
    as_of = {"height": tip, "hash": headers[tip].hash_hex, "time": iso(headers[tip].time)}
    meta = {"as_of_block": as_of, "license": "CC-BY-4.0", "source": "Bitcoin block headers from the peer-to-peer network, verified from genesis"}

    datasets = {
        "difficulty-adjustments": difficulty_adjustments(headers, chainwork),
        "hashrate-daily": hashrate_daily(headers, chainwork),
    }
    manifest = {"as_of_block": as_of, "datasets": {}}
    for name, rows in datasets.items():
        manifest["datasets"][name] = write(name, rows, meta)
        print(f"{name}: {len(rows):,} rows")
    (DATA / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    update_readme(headers, datasets)
    print(f"As of block {tip:,} ({as_of['time']}).")


def long_date(ts: int) -> str:
    moment = datetime.fromtimestamp(ts, tz=timezone.utc)
    return f"{moment.day} {moment:%B %Y}"


def update_readme(headers: list[chain.Header], datasets: dict[str, list[dict]]) -> None:
    """Rewrite the block between the README's latest markers, so its first lines carry
    the current figures as text."""
    readme = ROOT / "README.md"
    text = readme.read_text()
    start, end = "<!-- latest:start -->", "<!-- latest:end -->"
    if start not in text or end not in text:
        return
    tip = len(headers) - 1
    moment = datetime.fromtimestamp(headers[tip].time, tz=timezone.utc)
    current = datasets["difficulty-adjustments"][-1]
    last = current  # the period in progress began at the latest adjustment
    daily = datasets["hashrate-daily"][-1]
    block = "\n".join([
        start,
        f"As of block {tip:,} ({moment.day} {moment:%B %Y}, {moment:%H:%M} UTC):",
        "",
        "| | |",
        "|---|---|",
        f"| Difficulty | {current['difficulty'] / 1e12:,.2f}T |",
        f"| Latest adjustment | {last['change_pct']:+.2f}% at block {last['start_height']:,} ({long_date(headers[last['start_height']].time)}) |",
        f"| Estimated network hashrate, last 2,016 blocks | {daily['hashrate_2016_hs'] / 1e18:,.0f} EH/s |",
        f"| Difficulty periods recorded | {len(datasets['difficulty-adjustments']):,}, from January 2009 |",
        end,
    ])
    before, rest = text.split(start, 1)
    after = rest.split(end, 1)[1]
    readme.write_text(before + block + after)


if __name__ == "__main__":
    main()

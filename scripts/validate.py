"""Check the published files against their schema, their manifest and the chain rules.

    python scripts/validate.py

Runs in CI on every commit. Standard library only. Exits non-zero on the first class
of problem it finds, listing every instance.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import sys
from datetime import date, datetime
from pathlib import Path

import build_metadata

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DIFF1_TARGET = 0xFFFF * 2**208
NULLABLE = {
    ("difficulty-adjustments", "change_pct"), ("difficulty-adjustments", "hashrate_hs"),
    ("hashrate-daily", "hashrate_144_hs"), ("hashrate-daily", "hashrate_2016_hs"),
}

problems: list[str] = []


def problem(message: str) -> None:
    problems.append(message)


def bits_to_target(bits: int) -> int:
    size, word = bits >> 24, bits & 0x007FFFFF
    return word >> 8 * (3 - size) if size <= 3 else word << 8 * (size - 3)


def parse(value: str, kind: str):
    if kind == "integer":
        return int(value)
    if kind == "number":
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("not finite")
        return number
    if kind == "datetime":
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    if kind == "date":
        return date.fromisoformat(value)
    if kind == "boolean":
        if value not in ("true", "false"):
            raise ValueError("not true or false")
        return value == "true"
    return value


def read(resource: dict) -> list[dict]:
    path = ROOT / resource["path"]
    fields = resource["schema"]["fields"]
    with path.open(newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != [f["name"] for f in fields]:
            problem(f"{path.name}: columns {reader.fieldnames} do not match datapackage.json")
            return []
        rows = []
        for line, raw in enumerate(reader, start=2):
            row = {}
            for field in fields:
                value = raw[field["name"]]
                if value == "":
                    if (resource["name"], field["name"]) not in NULLABLE:
                        problem(f"{path.name}:{line}: {field['name']} is empty")
                    row[field["name"]] = None
                    continue
                try:
                    row[field["name"]] = parse(value, field["type"])
                except ValueError as error:
                    problem(f"{path.name}:{line}: {field['name']}={value!r} is not a valid {field['type']} ({error})")
            rows.append(row)
    return rows


def check_manifest(manifest: dict) -> None:
    for name, entry in manifest["datasets"].items():
        for filename, meta in entry["files"].items():
            body = (DATA / filename).read_bytes()
            if len(body) != meta["bytes"] or hashlib.sha256(body).hexdigest() != meta["sha256"]:
                problem(f"{filename}: size or SHA-256 differs from manifest.json")
        with (DATA / f"{name}.json").open() as handle:
            json_rows = json.load(handle)["rows"]
        if len(json_rows) != entry["rows"]:
            problem(f"{name}.json: {len(json_rows)} rows; manifest says {entry['rows']}")


def check_adjustments(rows: list[dict], tip: int) -> None:
    for index, row in enumerate(rows):
        epoch = row["epoch"]
        if epoch != index:
            problem(f"difficulty-adjustments: epoch {epoch} at position {index}; epochs must be contiguous from 0")
        if row["start_height"] != epoch * 2016:
            problem(f"difficulty-adjustments: epoch {epoch} starts at {row['start_height']}, not {epoch * 2016}")
        if row["end_height"] != row["start_height"] + row["blocks"] - 1:
            problem(f"difficulty-adjustments: epoch {epoch} end_height does not match blocks")
        last = index == len(rows) - 1
        if row["complete"] != (row["blocks"] == 2016) or (not row["complete"] and not last):
            problem(f"difficulty-adjustments: epoch {epoch} complete flag is wrong")
        expected = DIFF1_TARGET / bits_to_target(int(row["bits"], 16))
        if (row["hashrate_hs"] is None) != (epoch == 0):
            problem(f"difficulty-adjustments: epoch {epoch} hashrate_hs may be empty only for epoch 0")
        if abs(row["difficulty"] - expected) > expected * 1e-12:
            problem(f"difficulty-adjustments: epoch {epoch} difficulty does not match its bits")
        if index:
            change = (row["difficulty"] / rows[index - 1]["difficulty"] - 1) * 100
            if row["change_pct"] is None or abs(row["change_pct"] - round(change, 4)) > 1e-9:
                problem(f"difficulty-adjustments: epoch {epoch} change_pct does not recompute")
    if rows and rows[-1]["end_height"] != tip:
        problem(f"difficulty-adjustments: ends at {rows[-1]['end_height']}, manifest tip is {tip}")


def check_daily(rows: list[dict], tip: int) -> None:
    for row in rows:
        for window in (144, 2016):
            if (row[f"hashrate_{window}_hs"] is None) != (row["height"] < window):
                problem(f"hashrate-daily: {row['date']} hashrate_{window}_hs may be empty only before block {window}")
    for previous, row in zip(rows, rows[1:]):
        if row["date"] <= previous["date"]:
            problem(f"hashrate-daily: {row['date']} is not after {previous['date']}")
    total = sum(row["blocks"] for row in rows)
    if total != tip + 1:
        problem(f"hashrate-daily: {total:,} blocks counted; the chain has {tip + 1:,}")


def check_schema_org(package: dict) -> None:
    """The package carries the identifiers; each table names the package it is part of."""
    folder = ROOT / "dist" / "schema-org"
    whole = folder / f"{package['name']}.jsonld"
    if not whole.exists():
        problem(f"{whole.relative_to(ROOT)} is missing; run scripts/build_metadata.py")
        return
    parts = json.loads(whole.read_text()).get("hasPart", [])
    expected = [{"@type": "Dataset", "name": r["title"], "url": r["homepage"]} for r in package["resources"]]
    if parts != expected:
        problem(f"{whole.relative_to(ROOT)}: hasPart must list every table, in order")
    for resource in package["resources"]:
        table = json.loads((folder / f"{resource['name']}.jsonld").read_text())
        for key in ("identifier", "sameAs"):
            if key in table:
                problem(f"dist/schema-org/{resource['name']}.jsonld: {key} belongs to the package, not to a table")
        if table.get("isPartOf", {}).get("name") != package["title"]:
            problem(f"dist/schema-org/{resource['name']}.jsonld: isPartOf must name the package")


def main() -> None:
    package = json.loads((ROOT / "datapackage.json").read_text())
    manifest = json.loads((DATA / "manifest.json").read_text())
    tip = manifest["as_of_block"]["height"]
    check_manifest(manifest)
    resources = {r["name"]: r for r in package["resources"]}
    # Data Package v2: the package and every table must say which standard they follow.
    if package.get("$schema") != "https://datapackage.org/profiles/2.0/datapackage.json":
        problem("datapackage.json: $schema must be the Data Package 2.0 profile")
    for name, resource in resources.items():
        if resource.get("type") != "table":
            problem(f"datapackage.json: resource {name} needs \"type\": \"table\"")
    # Every platform's metadata is generated from datapackage.json and must not drift.
    for path in build_metadata.stale():
        problem(f"{path.relative_to(ROOT)} differs from datapackage.json; run scripts/build_metadata.py")
    check_schema_org(package)
    if set(resources) != set(manifest["datasets"]):
        problem("datapackage.json and manifest.json list different datasets")
    check_adjustments(read(resources["difficulty-adjustments"]), tip)
    check_daily(read(resources["hashrate-daily"]), tip)
    if problems:
        print("\n".join(problems[:50]), file=sys.stderr)
        print(f"\n{len(problems)} problem(s).", file=sys.stderr)
        sys.exit(1)
    print(f"All files valid, as of block {tip:,}.")


if __name__ == "__main__":
    main()

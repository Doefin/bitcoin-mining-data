"""Publish one release's files to Zenodo as a new version, which gets its own DOI.

    python scripts/publish_zenodo.py --tag epoch-485 --target sandbox --dry-run
    ZENODO_TOKEN=... python scripts/publish_zenodo.py --tag epoch-485 --target sandbox
    ZENODO_TOKEN=... python scripts/publish_zenodo.py --tag epoch-486 --target production --record 1234567

--record is any published record of this dataset on that Zenodo site. Leave it out
only for the very first publication there: a new record, with a new concept DOI, is
then created. --dry-run prints what would be sent and touches nothing.

Uses Zenodo's records API, which records "Doefin Research" as an organisation; the
GitHub add-on would record it as a person. The record's text comes from
dist/zenodo/metadata.json, which build_metadata.py writes from datapackage.json.
The token needs the deposit:write and deposit:actions scopes. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASES = {"sandbox": "https://sandbox.zenodo.org", "production": "https://zenodo.org"}
FILES = [
    "data/difficulty-adjustments.csv",
    "data/difficulty-adjustments.json",
    "data/hashrate-daily.csv",
    "data/hashrate-daily.json",
    "data/manifest.json",
    "datapackage.json",
    "croissant.json",
    "CITATION.cff",
    "DATASHEET.md",
    "README.md",
    "LICENSE",
]


def record_body(tag: str) -> dict:
    body = json.loads((ROOT / "dist" / "zenodo" / "metadata.json").read_text())
    package = json.loads((ROOT / "datapackage.json").read_text())
    metadata = body["metadata"]
    metadata["version"] = tag
    metadata["publication_date"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    metadata["related_identifiers"] = [{
        "identifier": f"{package['repository']}/tree/{tag}",
        "scheme": "url",
        "relation_type": {"id": "issupplementto"},
    }]
    return body


def call(method: str, url: str, token: str, body=None, data: bytes | None = None) -> dict:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    payload = None
    if body is not None:
        payload, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    elif data is not None:
        payload, headers["Content-Type"] = data, "application/octet-stream"
    request = urllib.request.Request(url, data=payload, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            text = response.read()
    except urllib.error.HTTPError as error:
        detail = error.read()[:800].decode(errors="replace")
        sys.exit(f"{method} {url} failed with HTTP {error.code}: {detail}")
    return json.loads(text) if text else {}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--tag", required=True, help="the GitHub release tag, for example epoch-485")
    parser.add_argument("--target", choices=sorted(BASES), default="sandbox")
    parser.add_argument("--record", help="any published record of this dataset on that site")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    base, body = BASES[args.target], record_body(args.tag)
    paths = [ROOT / f for f in FILES]
    missing = [str(p.relative_to(ROOT)) for p in paths if not p.exists()]
    if missing:
        sys.exit(f"Missing files: {', '.join(missing)}")
    if args.dry_run:
        print(json.dumps(body, indent=2))
        for path in paths:
            print(f"{path.stat().st_size:>10,} bytes  {path.relative_to(ROOT)}")
        print(f"Would publish to {base}, " + (f"as a new version of record {args.record}." if args.record else "as a new record."))
        return

    token = os.environ.get("ZENODO_TOKEN")
    if not token:
        sys.exit("ZENODO_TOKEN is not set.")
    api = f"{base}/api/records"
    if args.record:
        latest = call("GET", f"{api}/{args.record}/versions/latest", token)
        draft = call("POST", f"{api}/{latest['id']}/versions", token)
        # A new version starts as a copy of the last one; replace its metadata in full.
        draft = call("PUT", f"{api}/{draft['id']}/draft", token, body=body)
    else:
        draft = call("POST", api, token, body=body)
    draft_id = draft["id"]
    print(f"Draft {draft_id} created on {base}.")

    keys = [p.name for p in paths]
    call("POST", f"{api}/{draft_id}/draft/files", token, body=[{"key": k} for k in keys])
    for path, key in zip(paths, keys):
        quoted = urllib.parse.quote(key)
        call("PUT", f"{api}/{draft_id}/draft/files/{quoted}/content", token, data=path.read_bytes())
        call("POST", f"{api}/{draft_id}/draft/files/{quoted}/commit", token)
        print(f"  uploaded {key}")

    record = call("POST", f"{api}/{draft_id}/draft/actions/publish", token)
    doi = record.get("pids", {}).get("doi", {}).get("identifier") or record.get("doi", "")
    concept = record.get("conceptdoi") or record.get("parent", {}).get("pids", {}).get("doi", {}).get("identifier", "")
    result = {"record": record.get("id", draft_id), "doi": doi, "concept_doi": concept,
              "url": record.get("links", {}).get("self_html", "")}
    print(json.dumps(result, indent=2))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            for key, value in result.items():
                out.write(f"{key}={value}\n")


if __name__ == "__main__":
    main()

"""Write every platform's metadata from datapackage.json, the single source.

    python scripts/build_metadata.py          # writes the files below
    python scripts/build_metadata.py --check  # exits 1 if any file is out of date

Writes:
    CITATION.cff                        GitHub's "Cite this repository" and Zenodo
    croissant.json                      MLCommons Croissant 1.1
    dist/zenodo/metadata.json           the record sent to Zenodo's API on each release
    dist/schema-org/<package>.jsonld    schema.org Dataset for the whole package, for doefin.com/data:
                                        the DOI and the Wikidata item belong here
    dist/schema-org/<dataset>.jsonld    schema.org Dataset for each table, for its page on doefin.com,
                                        naming the package it is part of

Change titles, descriptions, keywords or fields in datapackage.json, never in these
files: validate.py fails when they differ from what this script would write.
Standard library only. Run it after build_datasets.py, because croissant.json and the
schema.org files carry the current files' hashes and date.
"""
from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = "https://raw.githubusercontent.com/Doefin/bitcoin-mining-data/main/"
METHOD = (
    "Block headers downloaded from the Bitcoin peer-to-peer network and verified against "
    "the consensus rules from the genesis block. Hashrate by Bitcoin Core's getnetworkhashps "
    "method: the work over a window of blocks divided by the time it spans."
)
CROISSANT_TYPES = {
    "integer": "sc:Integer",
    "number": "sc:Float",
    "boolean": "sc:Boolean",
    "date": "sc:Date",
    "datetime": "sc:DateTime",
    "string": "sc:Text",
}
CROISSANT_CONTEXT = {
    "@language": "en",
    "@vocab": "https://schema.org/",
    "sc": "https://schema.org/",
    "cr": "http://mlcommons.org/croissant/",
    "rai": "http://mlcommons.org/croissant/RAI/",
    "dct": "http://purl.org/dc/terms/",
    "citeAs": "cr:citeAs",
    "column": "cr:column",
    "conformsTo": "dct:conformsTo",
    "data": {"@id": "cr:data", "@type": "@json"},
    "dataType": {"@id": "cr:dataType", "@type": "@vocab"},
    "examples": {"@id": "cr:examples", "@type": "@json"},
    "extract": "cr:extract",
    "field": "cr:field",
    "fileObject": "cr:fileObject",
    "fileSet": "cr:fileSet",
    "format": "cr:format",
    "includes": "cr:includes",
    "isLiveDataset": "cr:isLiveDataset",
    "jsonPath": "cr:jsonPath",
    "key": "cr:key",
    "md5": "cr:md5",
    "parentField": "cr:parentField",
    "path": "cr:path",
    "recordSet": "cr:recordSet",
    "references": "cr:references",
    "regex": "cr:regex",
    "repeated": "cr:repeated",
    "replace": "cr:replace",
    "separator": "cr:separator",
    "source": "cr:source",
    "subField": "cr:subField",
    "transform": "cr:transform",
    "fileProperty": "cr:fileProperty",
    "samplingRate": "cr:samplingRate",
    "equivalentProperty": "cr:equivalentProperty",
}


def load() -> tuple[dict, dict]:
    package = json.loads((ROOT / "datapackage.json").read_text())
    manifest = json.loads((ROOT / "data" / "manifest.json").read_text())
    return package, manifest


def role(package: dict, name: str) -> dict:
    return next(c for c in package["contributors"] if name in c["roles"])


def licence_url(package: dict) -> str:
    return package["licenses"][0]["path"]


def doi_url(package: dict) -> str | None:
    return f"https://doi.org/{package['conceptDoi']}" if package.get("conceptDoi") else None


def same_as(package: dict) -> list[str]:
    """Pages that identify the whole dataset: the repository, the Zenodo concept
    record and, once it exists, the Wikidata item."""
    urls = [package["repository"]]
    if doi_url(package):
        urls.append(doi_url(package))
    if package.get("wikidata"):
        urls.append(f"https://www.wikidata.org/wiki/{package['wikidata']}")
    return urls


def release_tag(manifest: dict) -> str:
    """The latest release: release.py tags each period, epoch-<n>, on the first daily
    run that includes it, so it is the period of the latest block."""
    return f"epoch-{manifest['as_of_block']['height'] // 2016}"


def citation_line(package: dict) -> str:
    creator = role(package, "creator")["title"]
    year = package["created"][:4]
    where = doi_url(package) or package["repository"]
    return f"{creator} ({year}). {package['title']} [Data set]. {where}"


def q(text: str) -> str:
    """A YAML double-quoted scalar. JSON string syntax is valid YAML."""
    return json.dumps(text, ensure_ascii=False)


def cff(package: dict) -> str:
    creator = role(package, "creator")
    lines = [
        "# Generated from datapackage.json by scripts/build_metadata.py. Do not edit by hand.",
        "cff-version: 1.2.0",
        'message: "If you use these data, please cite them as below."',
        "type: dataset",
        f"title: {q(package['title'])}",
        "abstract: >-",
        *("  " + line for line in textwrap.wrap(package["description"], 78)),
        "authors:",
        f"  - name: {q(creator['title'])}",
        f"    website: {q(creator['path'])}",
        f"repository-code: {q(package['repository'])}",
        f"url: {q(package['homepage'])}",
        f"license: {package['licenses'][0]['name']}",
    ]
    if package.get("conceptDoi"):
        lines += [
            f"doi: {q(package['conceptDoi'])}",
            "identifiers:",
            "  - type: doi",
            f"    value: {q(package['conceptDoi'])}",
            '    description: "Concept DOI: always resolves to the latest release."',
        ]
    lines += ["keywords:", *(f"  - {q(k)}" for k in package["keywords"])]
    return "\n".join(lines) + "\n"


def zenodo(package: dict) -> dict:
    """The record for Zenodo's API. publish_zenodo.py adds the version, the date and the
    link to the release tag when it publishes."""
    paragraphs = [
        package["description"],
        f"Canonical copy, scripts and documentation: {package['repository']}. "
        "Every field is defined in datapackage.json. Methods and known limits are in DATASHEET.md.",
    ]
    return {
        "metadata": {
            "resource_type": {"id": "dataset"},
            "title": package["title"],
            "creators": [{"person_or_org": {"type": "organizational", "name": role(package, "creator")["title"]}}],
            "publisher": role(package, "publisher")["title"],
            "description": "".join(f"<p>{p}</p>" for p in paragraphs),
            "rights": [{"id": package["licenses"][0]["name"].lower()}],
            "subjects": [{"subject": k} for k in package["keywords"]],
            "languages": [{"id": "eng"}],
            "related_identifiers": [
                {"identifier": package["repository"], "scheme": "url", "relation_type": {"id": "issupplementto"}}
            ],
        },
        "files": {"enabled": True},
        "access": {"record": "public", "files": "public"},
    }


def croissant(package: dict, manifest: dict) -> dict:
    files = {name: meta for entry in manifest["datasets"].values() for name, meta in entry["files"].items()}
    distribution, record_sets = [], []
    for resource in package["resources"]:
        filename = Path(resource["path"]).name
        distribution.append({
            "@type": "cr:FileObject",
            "@id": filename,
            "name": filename,
            "contentUrl": RAW + resource["path"],
            "encodingFormat": "text/csv",
            "sha256": files[filename]["sha256"],
        })
        name = resource["name"]
        keys = [{"@id": f"{name}/{key}"} for key in resource["schema"]["primaryKey"]]
        record_sets.append({
            "@type": "cr:RecordSet",
            "@id": name,
            "name": name,
            "description": resource["description"],
            "key": keys[0] if len(keys) == 1 else keys,
            "field": [
                {
                    "@type": "cr:Field",
                    "@id": f"{name}/{field['name']}",
                    "name": field["name"],
                    "description": field["description"],
                    "dataType": CROISSANT_TYPES[field["type"]],
                    "source": {"fileObject": {"@id": filename}, "extract": {"column": field["name"]}},
                }
                for field in resource["schema"]["fields"]
            ],
        })
    creator, publisher = role(package, "creator"), role(package, "publisher")
    return {
        "@context": CROISSANT_CONTEXT,
        "@type": "sc:Dataset",
        "conformsTo": "http://mlcommons.org/croissant/1.1",
        "name": package["name"],
        "description": package["description"],
        "url": package["homepage"],
        "sameAs": same_as(package),
        "license": licence_url(package),
        "creator": {"@type": "Organization", "name": creator["title"], "url": creator["path"]},
        "publisher": {"@type": "Organization", "name": publisher["title"], "url": publisher["path"]},
        "datePublished": package["created"][:10],
        "dateModified": manifest["as_of_block"]["time"][:10],
        "version": package["version"],
        "keywords": package["keywords"],
        "isLiveDataset": True,
        "citeAs": citation_line(package),
        "distribution": distribution,
        "recordSet": record_sets,
    }


def downloads(resource: dict) -> list[dict]:
    json_path = resource["path"].removesuffix(".csv") + ".json"
    return [
        {"@type": "DataDownload", "encodingFormat": "text/csv", "contentUrl": RAW + resource["path"]},
        {"@type": "DataDownload", "encodingFormat": "application/json", "contentUrl": RAW + json_path},
    ]


def common(package: dict, manifest: dict) -> dict:
    """What the package and each table say alike: who made it, its licence and its dates."""
    creator, publisher = role(package, "creator"), role(package, "publisher")
    return {
        "version": release_tag(manifest),
        "creator": {"@type": "Organization", "name": creator["title"], "url": creator["path"]},
        "publisher": {"@type": "Organization", "name": publisher["title"], "url": publisher["path"]},
        "license": licence_url(package),
        "isAccessibleForFree": True,
        "keywords": package["keywords"],
        "temporalCoverage": f"{package['temporalCoverageStart']}/..",
        "dateModified": manifest["as_of_block"]["time"][:10],
        "measurementTechnique": METHOD,
    }


def schema_org_package(package: dict, manifest: dict) -> dict:
    """The whole package. The DOI, the repository and the Wikidata item identify the
    package, so they are here and not on the tables."""
    dataset = {
        "@context": "https://schema.org",
        "@type": "Dataset",
        "name": package["title"],
        "description": package["description"],
        "url": package["homepage"],
        "sameAs": same_as(package),
        **common(package, manifest),
        "distribution": [item for resource in package["resources"] for item in downloads(resource)],
        "hasPart": [
            {"@type": "Dataset", "name": resource["title"], "url": resource["homepage"]}
            for resource in package["resources"]
        ],
    }
    if doi_url(package):
        dataset["identifier"] = doi_url(package)
    return dataset


def schema_org(package: dict, resource: dict, manifest: dict) -> dict:
    """One table. It names the package it is part of instead of claiming the package's
    identifiers, so search engines keep the two tables apart."""
    part_of = {"@type": "Dataset", "name": package["title"], "url": package["homepage"]}
    if doi_url(package):
        part_of["identifier"] = doi_url(package)
    return {
        "@context": "https://schema.org",
        "@type": "Dataset",
        "name": resource["title"],
        "description": resource["description"],
        "url": resource["homepage"],
        "isPartOf": part_of,
        **common(package, manifest),
        "variableMeasured": [
            {"@type": "PropertyValue", "name": field["name"], "description": field["description"]}
            for field in resource["schema"]["fields"]
        ],
        "distribution": downloads(resource),
    }


def dump(value: dict) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def outputs() -> dict[Path, str]:
    package, manifest = load()
    files = {
        ROOT / "CITATION.cff": cff(package),
        ROOT / "croissant.json": dump(croissant(package, manifest)),
        ROOT / "dist" / "zenodo" / "metadata.json": dump(zenodo(package)),
    }
    files[ROOT / "dist" / "schema-org" / f"{package['name']}.jsonld"] = dump(schema_org_package(package, manifest))
    for resource in package["resources"]:
        files[ROOT / "dist" / "schema-org" / f"{resource['name']}.jsonld"] = dump(schema_org(package, resource, manifest))
    return files


def stale() -> list[Path]:
    return [path for path, text in outputs().items() if not path.exists() or path.read_text() != text]


def main() -> None:
    if "--check" in sys.argv:
        out_of_date = stale()
        for path in out_of_date:
            print(f"{path.relative_to(ROOT)} is out of date", file=sys.stderr)
        sys.exit(1 if out_of_date else 0)
    for path, text in outputs().items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()

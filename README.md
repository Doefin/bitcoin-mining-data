# Bitcoin mining difficulty and network data

Free datasets for research on Bitcoin mining difficulty and network hashrate, from the genesis block to the latest block. Every value is computed from block headers downloaded from the Bitcoin peer-to-peer network and checked against the consensus rules. Published by [Doefin Research](https://doefin.com/data) under [CC BY 4.0](LICENSE).

<!-- latest:start -->
As of block 978,684 (4 December 2026, 01:14 UTC):

| | |
|---|---|
| Difficulty | 145.09T |
| Latest adjustment | +7.61% at block 977,760 (27 November 2026) |
| Estimated network hashrate, last 2,016 blocks | 1,003 EH/s |
| Difficulty periods recorded | 486, from January 2009 |
<!-- latest:end -->

## Datasets

| File | One row per | Coverage | Read more |
|---|---|---|---|
| [`data/difficulty-adjustments.csv`](data/difficulty-adjustments.csv) ([JSON](data/difficulty-adjustments.json)) | Difficulty period of 2,016 blocks | Epoch 0 (January 2009) to the period in progress | [doefin.com/data/difficulty](https://doefin.com/data/difficulty) |
| [`data/hashrate-daily.csv`](data/hashrate-daily.csv) ([JSON](data/hashrate-daily.json)) | UTC day | 3 January 2009 to the latest block | [doefin.com/data/hashrate](https://doefin.com/data/hashrate) |

Every field is defined in [`datapackage.json`](datapackage.json), a [Frictionless Data Package](https://datapackage.org/) (version 2). [`croissant.json`](croissant.json) describes the same tables in [MLCommons Croissant](https://docs.mlcommons.org/croissant/), for machine learning tools. [`data/manifest.json`](data/manifest.json) gives the block the files were built at, their row counts and their SHA-256 hashes. [`DATASHEET.md`](DATASHEET.md) sets out why the data exist, how they are made, which rows still change and their known limits.

## Load the data

No key and no sign-up. The files update once a day.

```python
import pandas as pd

url = "https://raw.githubusercontent.com/Doefin/bitcoin-mining-data/main/data/difficulty-adjustments.csv"
adjustments = pd.read_csv(url, parse_dates=["start_time", "end_time"])
```

```r
adjustments <- read.csv("https://raw.githubusercontent.com/Doefin/bitcoin-mining-data/main/data/difficulty-adjustments.csv")
```

```js
const response = await fetch("https://raw.githubusercontent.com/Doefin/bitcoin-mining-data/main/data/hashrate-daily.json");
const { rows } = await response.json();
```

Each difficulty adjustment is tagged as a [release](https://github.com/Doefin/bitcoin-mining-data/releases) and archived on [Zenodo](https://doi.org/10.5281/zenodo.24763653) with its own DOI, so you can cite the exact version you used.

## Examples

Two short notebooks in [`examples/`](examples/) run against these files, locally or straight from GitHub. They need pandas and matplotlib ([`examples/requirements.txt`](examples/requirements.txt)).

- [Every Bitcoin difficulty adjustment](examples/01-difficulty-adjustments.ipynb): the level of difficulty since 2009, the size of each adjustment and how fast blocks came.
- [How noisy is a daily hashrate estimate?](examples/02-how-noisy-is-hashrate.ipynb): a one-day window against a two-week window, and why sources differ.

## How the files are built

1. [`scripts/sync_headers.py`](scripts/sync_headers.py) downloads every block header from Bitcoin nodes over the peer-to-peer protocol. A second node is asked for anything newer. If the network replaces the latest blocks, the files follow the chain with the most work.
2. [`scripts/chain.py`](scripts/chain.py) checks every header. It must link to the header before it and meet its proof of work. Its nBits must be what the difficulty rule requires at its height, and its time must be later than the median of the 11 before it. The first header must be the genesis block.
3. [`scripts/build_datasets.py`](scripts/build_datasets.py) computes the datasets from the verified headers.
4. [`scripts/build_metadata.py`](scripts/build_metadata.py) writes [`CITATION.cff`](CITATION.cff), [`croissant.json`](croissant.json) and the files in [`dist/`](dist/) from `datapackage.json`, so every copy of the metadata says the same thing.
5. [`scripts/validate.py`](scripts/validate.py) checks the files against the schema, the chain rules and the metadata.

The scripts use the Python 3.12 standard library only. To rebuild everything yourself:

```sh
python scripts/sync_headers.py && python scripts/build_datasets.py && python scripts/build_metadata.py && python scripts/validate.py
```

Hashrate is an estimate, not a count. It is the work the difficulty implies, divided by the time the blocks took, by the same method as Bitcoin Core's `getnetworkhashps`. Miners set block timestamps, which can be out of order by an hour or more, so short windows are noisy. The full methods are at [doefin.com/methodology](https://doefin.com/methodology).

## Independent checks

The first release, built at block 978,487, was compared with two sources it does not depend on:

- a separate snapshot built from block dumps in August 2026: all 477 difficulty periods it covers match on start height, start time and difficulty;
- a public block explorer: 20 block hashes, at random heights, match.

## Related open data

[Open Bitcoin Metrics](https://github.com/diegorllanos/open-bitcoin-metrics) publishes daily Bitcoin series built from a full node under CC BY 4.0 ([DOI](https://doi.org/10.5281/zenodo.21156871)). They include difficulty, an estimated hashrate, fees and miner revenue. Its hashrate uses a seven-day window, so its values differ from the ones here.

## Cite

> Doefin Research (2026). *Bitcoin mining difficulty and network data* [Data set]. Zenodo. https://doi.org/10.5281/zenodo.24763653

This DOI always points to the latest release. Each release has its own DOI too, listed in its release notes and on Zenodo; cite that one to refer to exactly the data you used. The "Cite this repository" button on GitHub gives the citation as BibTeX and APA, from [`CITATION.cff`](CITATION.cff).

## Licence

[CC BY 4.0](LICENSE). You may share and adapt the data, including for commercial use, as long as you credit Doefin Research and link to the licence.

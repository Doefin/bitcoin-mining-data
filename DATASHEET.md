# Datasheet: Bitcoin mining difficulty and network data

This datasheet follows the questions in [Datasheets for Datasets](https://arxiv.org/abs/1803.09010) (Gebru et al., Communications of the ACM, 2021). It covers both datasets in this repository: `difficulty-adjustments` and `hashrate-daily`. Every field is defined in [`datapackage.json`](datapackage.json).

## Motivation

**Why the data exist.** They give researchers an open, citable record of Bitcoin's mining difficulty and network hashrate from the genesis block. Anyone can rebuild every value from the Bitcoin network with the scripts in this repository.

**Who made them.** Doefin Research. The publisher is Doefin Ltd, Port Louis, Mauritius.

**Who pays for them.** Doefin Ltd. The data are free, and nothing is sold from them.

## Composition

**What one row is.**

| Dataset | One row per | First row |
|---|---|---|
| `difficulty-adjustments` | Difficulty period of 2,016 blocks | Epoch 0, January 2009 |
| `hashrate-daily` | UTC day with at least one block | 3 January 2009 |

Row counts, file sizes and SHA-256 hashes for the current files are in [`data/manifest.json`](data/manifest.json).

**Is it complete?** Yes. Every block from the genesis block to the latest block is counted. Nothing is sampled.

**Empty values, by design.**

| Dataset | Field | Empty when |
|---|---|---|
| `difficulty-adjustments` | `change_pct`, `hashrate_hs` | Epoch 0, which has no earlier period |
| `hashrate-daily` | `hashrate_144_hs` | Before block 144 |
| `hashrate-daily` | `hashrate_2016_hs` | Before block 2,016 |

**Rows that still change.**

- The last row of `difficulty-adjustments` is the period in progress. It has `complete` set to `false`, and its values change every day until the period ends.
- The last row of `hashrate-daily` is the current UTC day, and it changes until the day ends.
- An earlier day's row can change after that day ends. A later block may carry an earlier timestamp, and it is then counted on the earlier day.

**Units.**

- Difficulty has no unit. It is the difficulty-1 target divided by the period's target.
- Hashrate is in hashes per second, stored as a number to 7 significant figures. Today's values exceed a 64-bit integer.
- Times are UTC, in ISO 8601 with a trailing `Z`.

**Personal data.** None. The files hold block header data only: no addresses, no transactions and nothing about people.

## Collection

1. [`scripts/sync_headers.py`](scripts/sync_headers.py) finds Bitcoin nodes through the network's DNS seeds. It downloads every block header over the peer-to-peer protocol, 2,000 at a time.
2. A second node is asked for anything newer, so one node cannot hold blocks back.
3. [`scripts/chain.py`](scripts/chain.py) checks every header from the genesis block:
   - it links to the header before it;
   - its hash meets the target set by its nBits;
   - its nBits is what the difficulty rule requires at its height (Bitcoin Core's `CalculateNextWorkRequired`);
   - its time is later than the median of the 11 headers before it.
4. No API, no third-party service and no Doefin system is used.

The files are rebuilt once a day at 00:20 UTC by a GitHub Actions workflow.

## Computation

| Value | How it is computed |
|---|---|
| `difficulty` | From the period's nBits, at full precision |
| `change_pct` | Change from the previous period's difficulty, in percent, to 4 decimal places |
| `duration_seconds` | From the last block of the previous period to the last block of this one. For epoch 0, from the genesis block. |
| `mean_block_interval_seconds` | `duration_seconds` divided by the number of block intervals, to 2 decimal places |
| Hashrate | Bitcoin Core's `getnetworkhashps` method: the work done over a window of blocks, divided by the time between the earliest and latest timestamps in it |
| Hashrate windows | The whole period in `difficulty-adjustments`; the last 144 and the last 2,016 blocks in `hashrate-daily` |
| Daily rows | Each block is counted on the UTC day of its timestamp. The row is read at the highest block with that day's timestamp. |

## Known limits

- **Hashrate is an estimate, not a count.** It is inferred from difficulty and block times. Block arrivals are random, so the statistical error is about 1 divided by the square root of the number of blocks. That is about 8% for 144 blocks and about 2% for 2,016 blocks.
- **Miners set block timestamps.** A timestamp can be out of order by an hour or more. Short windows and single days are therefore noisy.
- **Other sources give different hashrates.** They use other windows and other day boundaries. A difference of a few percent is expected, not an error.
- **These are not price or revenue series.** The files hold no US dollar values.
- **They are not a forecast** and not investment advice.

## Uses

The data suit research on difficulty adjustments, block times, hashrate growth and network security. They can serve as an input to energy and economic studies, as teaching material, or as a reference to check other series against.

## Distribution

- **Where:** this repository is the canonical copy. Each dataset is described at [doefin.com/data](https://doefin.com/data).
- **Licence:** [CC BY 4.0](LICENSE).
- **Formats:** CSV and JSON. Each JSON file also records the block it was built at, the licence and the source. [`croissant.json`](croissant.json) describes the tables in MLCommons Croissant.
- **Versions:** each difficulty adjustment is tagged as a [release](https://github.com/Doefin/bitcoin-mining-data/releases) named `epoch-<n>`. Each release is archived on [Zenodo](https://doi.org/10.5281/zenodo.24763653) with its own DOI. Cite a release's DOI to refer to exactly the data you used. The `version` in `datapackage.json` numbers the layout of the files, not the data.
- **Citation:** see [`CITATION.cff`](CITATION.cff), or the "Cite this repository" button on GitHub.

## Maintenance

- **Maintained by:** Doefin Research. Questions and error reports go to this repository's issues.
- **Updates:** daily, with one release per difficulty adjustment.
- **Corrections:** a correction is made in a new commit and noted in the next release. Past releases are never changed.
- **Chain reorganisations:** if the network replaces the latest blocks, the next daily run follows the chain with the most total work, as Bitcoin Core does. Only the rows those blocks touch change. A replacement deeper than 144 blocks stops the run, so that a person can look at it.
- **Rebuilding:** `python scripts/sync_headers.py && python scripts/build_datasets.py && python scripts/build_metadata.py && python scripts/validate.py`, with the Python 3.12 standard library only.

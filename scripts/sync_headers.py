"""Download every Bitcoin block header from the peer-to-peer network and verify it.

    python scripts/sync_headers.py            # extends .cache/headers.bin to the tip

Headers are fetched 2,000 at a time from ordinary Bitcoin nodes, each one checked
against the consensus rules in chain.py before it is kept. A second, different peer
is then asked for anything newer, so one node cannot hold back blocks.

If a peer is on a different branch near the tip (a chain reorganisation), the branch
with more total work wins, as it does in Bitcoin Core. Only the replaced headers are
rewritten. A branch that forks more than MAX_REORG blocks below the tip is refused,
because a reorganisation that deep needs a person to look at it.

No Doefin system and no third-party API is involved, so anyone can re-run this and
get byte-identical headers.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import chain
import p2p

CACHE = Path(__file__).resolve().parent.parent / ".cache" / "headers.bin"
MAX_REORG = 144  # about a day of blocks
GENESIS_RAW = bytes.fromhex(
    "0100000000000000000000000000000000000000000000000000000000000000000000003ba3edfd7a7b12b27ac72c3e67768f617fc81bc3888a51323a9fb8aa4b1e5e4a29ab5f49ffff001d1dac2b7c"
)


def locator(headers: list[chain.Header]) -> list[bytes]:
    """Block locator: the last 10 hashes, then exponentially sparser, then genesis."""
    hashes, step, index = [], 1, len(headers) - 1
    while index > 0:
        hashes.append(headers[index].hash)
        if len(hashes) >= 10:
            step *= 2
        index -= step
    hashes.append(headers[0].hash if headers else chain.GENESIS_HASH)
    return hashes


def fork_point(headers: list[chain.Header], parent: bytes) -> int | None:
    """Height of the stored header a peer's branch builds on, searched near the tip."""
    for height in range(len(headers) - 1, max(-1, len(headers) - 2 - MAX_REORG), -1):
        if headers[height].hash == parent:
            return height
    return None


def fetch(peer, headers: list[chain.Header], first: list[chain.Header]) -> None:
    """Verify and append `first`, then keep asking `peer` until it has nothing newer."""
    batch = first
    while batch:
        for header in batch:
            chain.verify_next(headers, header)
            headers.append(header)
        if len(batch) < 2000:
            return
        batch = [chain.parse(raw) for raw in peer.get_headers(locator(headers))]


def extend(peer, headers: list[chain.Header], log=print) -> tuple[list[chain.Header], int]:
    """Bring `headers` up to `peer`'s tip, following it onto another branch only if that
    branch has more work. Returns the chain kept and the first height that changed."""
    unchanged = len(headers)
    fresh = [chain.parse(raw) for raw in peer.get_headers(locator(headers))]
    if not fresh:
        return headers, unchanged
    if fresh[0].prev == headers[-1].hash:
        fetch(peer, headers, fresh)
        return headers, unchanged

    fork = fork_point(headers, fresh[0].prev)
    if fork is None:
        raise chain.ChainError(
            f"{peer.host} is on a branch that forks more than {MAX_REORG} blocks below the tip; refusing to follow it"
        )
    branch = headers[:fork + 1]
    fetch(peer, branch, fresh)
    old_work = sum(chain.work(h.bits) for h in headers[fork + 1:])
    new_work = sum(chain.work(h.bits) for h in branch[fork + 1:])
    if new_work <= old_work:
        log(f"{peer.host} is on a branch with less work after block {fork:,}; kept the stored chain.")
        return headers, unchanged
    log(
        f"Reorganisation: {len(headers) - fork - 1} block(s) after {fork:,} replaced by "
        f"{len(branch) - fork - 1} from {peer.host}, which has more work."
    )
    return branch, fork + 1


def save(path: Path, headers: list[chain.Header], first_changed: int) -> None:
    """Rewrite the stored file from `first_changed` on; earlier bytes are untouched."""
    offset = first_changed * chain.HEADER_SIZE
    with path.open("r+b") as handle:
        handle.truncate(offset)
        handle.seek(offset)
        handle.write(b"".join(chain.raw(h) for h in headers[first_changed:]))


def sync(path: Path = CACHE, log=print) -> list[chain.Header]:
    path.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    headers = chain.load(path)
    log(f"Loaded and re-verified {len(headers):,} stored headers.")
    if not headers:
        # Genesis is never sent by peers in reply to getheaders; it is a constant.
        genesis = chain.parse(GENESIS_RAW)
        chain.verify_next(headers, genesis)
        headers.append(genesis)
        path.write_bytes(GENESIS_RAW)

    used: set[str] = set()
    headers, first = from_a_peer(path, headers, used, log)
    # Ask a second peer too, so one dishonest node cannot hold back blocks.
    headers, second = from_a_peer(path, headers, used, log)
    log(f"Tip {len(headers) - 1:,} {headers[-1].hash_hex}, checked with {first} and {second}. {time.time() - started:.0f}s.")
    return headers


def from_a_peer(path: Path, headers: list[chain.Header], used: set[str], log, tries: int = 3):
    """Extend from one peer, moving on to another if a peer stops answering. Headers
    already verified are kept on disk even when their peer fails part-way."""
    for _ in range(tries):
        peer = p2p.connect(exclude=used)
        used.add(peer.host)
        log(f"Connected to {peer.host} (reports height {peer.start_height:,}).")
        before = len(headers)
        try:
            headers, changed = extend(peer, headers, log)
        except (TimeoutError, ConnectionError, OSError) as error:
            # On the normal path extend() appends in place, so `headers` holds every
            # header verified before the failure. A failed switch of branch changes nothing.
            save(path, headers, before)
            log(f"{peer.host} stopped answering ({error}); trying another node.")
            continue
        finally:
            peer.close()
        save(path, headers, changed)
        return headers, peer.host
    raise ConnectionError(f"{tries} nodes in a row stopped answering")


if __name__ == "__main__":
    try:
        sync()
    except (chain.ChainError, ConnectionError, TimeoutError) as error:
        print(f"FAILED: {error}", file=sys.stderr)
        sys.exit(1)

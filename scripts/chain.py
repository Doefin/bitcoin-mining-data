"""Bitcoin header-chain rules, checked the way Bitcoin Core checks them.

Every header we publish a figure from has passed four checks:
  1. it names the previous header's hash;
  2. its hash meets the target its own nBits encodes (proof of work);
  3. its nBits is exactly what the difficulty rule requires at that height;
  4. its timestamp is later than the median of the 11 before it.
The first header must be the genesis block. So a peer cannot feed us a made-up chain:
it would need the proof of work behind it.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

from p2p import sha256d

GENESIS_HASH = bytes.fromhex("000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f")[::-1]
POW_LIMIT = 0x00000000FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF
DIFF1_TARGET = 0xFFFF * 2**208  # the target at difficulty 1 (nBits 0x1d00ffff)
INTERVAL = 2016  # blocks per difficulty period
TARGET_TIMESPAN = 14 * 24 * 60 * 60  # two weeks, in seconds
HEADER_SIZE = 80


def bits_to_target(bits: int) -> int:
    size = bits >> 24
    word = bits & 0x007FFFFF
    return word >> 8 * (3 - size) if size <= 3 else word << 8 * (size - 3)


def target_to_bits(target: int) -> int:
    size = (target.bit_length() + 7) // 8
    compact = target << 8 * (3 - size) if size <= 3 else target >> 8 * (size - 3)
    if compact & 0x00800000:
        compact >>= 8
        size += 1
    return compact | (size << 24)


def difficulty(bits: int) -> float:
    return DIFF1_TARGET / bits_to_target(bits)


def work(bits: int) -> int:
    """Expected hashes to find one block at this target: what Bitcoin Core adds to chainwork."""
    return (1 << 256) // (bits_to_target(bits) + 1)


@dataclass(frozen=True)
class Header:
    version: int
    prev: bytes
    merkle_root: bytes
    time: int
    bits: int
    nonce: int
    hash: bytes  # internal byte order

    @property
    def hash_hex(self) -> str:
        return self.hash[::-1].hex()


def parse(raw: bytes) -> Header:
    version, prev, merkle_root, time, bits, nonce = struct.unpack("<i32s32sIII", raw)
    return Header(version, prev, merkle_root, time, bits, nonce, sha256d(raw))


def required_bits(height: int, headers: list[Header]) -> int:
    """The nBits the consensus rules require at `height` (mainnet; no min-difficulty exception)."""
    previous = headers[height - 1]
    if height % INTERVAL:
        return previous.bits
    first = headers[height - INTERVAL]
    timespan = min(max(previous.time - first.time, TARGET_TIMESPAN // 4), TARGET_TIMESPAN * 4)
    target = bits_to_target(previous.bits) * timespan // TARGET_TIMESPAN
    return target_to_bits(min(target, POW_LIMIT))


class ChainError(ValueError):
    pass


def verify_next(headers: list[Header], candidate: Header) -> None:
    height = len(headers)
    if height == 0:
        if candidate.hash != GENESIS_HASH:
            raise ChainError("the first header is not the genesis block")
        return
    if candidate.prev != headers[-1].hash:
        raise ChainError(f"header {height} does not follow header {height - 1}")
    if int.from_bytes(candidate.hash, "little") > bits_to_target(candidate.bits):
        raise ChainError(f"header {height} fails proof of work")
    if candidate.bits != required_bits(height, headers):
        raise ChainError(f"header {height} has nBits {candidate.bits:08x}; the rule requires {required_bits(height, headers):08x}")
    previous_times = sorted(h.time for h in headers[-11:])
    if candidate.time <= previous_times[len(previous_times) // 2]:
        raise ChainError(f"header {height} is not later than the median of the previous 11")


def median_time_past(headers: list[Header], height: int) -> int:
    times = sorted(h.time for h in headers[max(0, height - 10):height + 1])
    return times[len(times) // 2]


def load(path: Path) -> list[Header]:
    """Load and fully re-verify a stored header file."""
    data = path.read_bytes() if path.exists() else b""
    headers: list[Header] = []
    for offset in range(0, len(data) - len(data) % HEADER_SIZE, HEADER_SIZE):
        candidate = parse(data[offset:offset + HEADER_SIZE])
        verify_next(headers, candidate)
        headers.append(candidate)
    return headers


def raw(header: Header) -> bytes:
    return struct.pack("<i32s32sIII", header.version, header.prev, header.merkle_root, header.time, header.bits, header.nonce)


def network_hashps(headers: list[Header], chainwork: list[int], height: int, blocks: int) -> float | None:
    """Bitcoin Core's getnetworkhashps(blocks, height): work over the window / its time span."""
    if height < blocks:
        return None
    window = headers[height - blocks:height + 1]
    span = max(h.time for h in window) - min(h.time for h in window)
    if span <= 0:
        return None
    return (chainwork[height] - chainwork[height - blocks]) / span


def chainwork_list(headers: list[Header]) -> list[int]:
    total, out = 0, []
    for header in headers:
        total += work(header.bits)
        out.append(total)
    return out

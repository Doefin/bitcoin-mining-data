"""A minimal Bitcoin peer-to-peer client: just enough to fetch headers and blocks.

Standard library only, so anyone can read it and re-run it. It speaks the protocol
described at https://developer.bitcoin.org/reference/p2p_networking.html and trusts
nothing a peer sends: every header is checked by `chain.py` before it is used.
"""
from __future__ import annotations

import hashlib
import random
import socket
import struct
import time

MAGIC = bytes.fromhex("f9beb4d9")  # mainnet
PROTOCOL_VERSION = 70016
USER_AGENT = b"/bitcoin-mining-data:0.1/"
DNS_SEEDS = [
    "seed.bitcoin.sipa.be",
    "dnsseed.bluematt.me",
    "seed.bitcoin.jonasschnelli.ch",
    "seed.btc.petertodd.net",
    "seed.bitcoin.sprovoost.nl",
    "dnsseed.emzy.de",
    "seed.bitcoin.wiz.biz",
]


def sha256d(data: bytes) -> bytes:
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


def varint(n: int) -> bytes:
    if n < 0xFD:
        return bytes([n])
    if n <= 0xFFFF:
        return b"\xfd" + struct.pack("<H", n)
    if n <= 0xFFFFFFFF:
        return b"\xfe" + struct.pack("<I", n)
    return b"\xff" + struct.pack("<Q", n)


def read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    first = buf[pos]
    if first < 0xFD:
        return first, pos + 1
    if first == 0xFD:
        return struct.unpack_from("<H", buf, pos + 1)[0], pos + 3
    if first == 0xFE:
        return struct.unpack_from("<I", buf, pos + 1)[0], pos + 5
    return struct.unpack_from("<Q", buf, pos + 1)[0], pos + 9


def discover_peers(limit: int = 40) -> list[tuple[str, int]]:
    """IPv4 addresses from the DNS seeds that Bitcoin Core itself uses."""
    found: set[tuple[str, int]] = set()
    for seed in DNS_SEEDS:
        try:
            for info in socket.getaddrinfo(seed, 8333, socket.AF_INET, socket.SOCK_STREAM):
                found.add((info[4][0], 8333))
        except OSError:
            continue
    peers = list(found)
    random.shuffle(peers)
    return peers[:limit]


class Peer:
    def __init__(self, host: str, port: int = 8333, timeout: float = 20.0):
        self.host = host
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.start_height = 0
        self._handshake()

    # -- framing -------------------------------------------------------------
    def send(self, command: str, payload: bytes = b"") -> None:
        header = MAGIC + command.encode().ljust(12, b"\0") + struct.pack("<I", len(payload)) + sha256d(payload)[:4]
        self.sock.sendall(header + payload)

    def _read_exact(self, n: int) -> bytes:
        chunks = []
        while n:
            chunk = self.sock.recv(min(n, 1 << 20))
            if not chunk:
                raise ConnectionError(f"{self.host} closed the connection")
            chunks.append(chunk)
            n -= len(chunk)
        return b"".join(chunks)

    def receive(self) -> tuple[str, bytes]:
        header = self._read_exact(24)
        if header[:4] != MAGIC:
            raise ConnectionError(f"{self.host} sent a message for another network")
        command = header[4:16].rstrip(b"\0").decode()
        length, checksum = struct.unpack("<I4s", header[16:24])
        payload = self._read_exact(length)
        if sha256d(payload)[:4] != checksum:
            raise ConnectionError(f"{self.host} sent a corrupt {command}")
        if command == "ping":
            self.send("pong", payload)
        return command, payload

    def wait_for(self, wanted: str, deadline: float = 60.0) -> bytes:
        end = time.time() + deadline
        while time.time() < end:
            command, payload = self.receive()
            if command == wanted:
                return payload
        raise TimeoutError(f"{self.host} did not send {wanted}")

    # -- handshake -----------------------------------------------------------
    def _handshake(self) -> None:
        empty_addr = struct.pack("<Q", 0) + bytes(10) + b"\xff\xff" + bytes(4) + struct.pack(">H", 8333)
        payload = (
            struct.pack("<iQq", PROTOCOL_VERSION, 0, int(time.time()))
            + empty_addr + empty_addr
            + struct.pack("<Q", random.getrandbits(64))
            + varint(len(USER_AGENT)) + USER_AGENT
            + struct.pack("<i", 0)
            + b"\x00"  # do not relay transactions to us
        )
        self.send("version", payload)
        got_version = got_verack = False
        end = time.time() + 30
        while not (got_version and got_verack):
            if time.time() > end:
                raise TimeoutError(f"{self.host} handshake timed out")
            command, body = self.receive()
            if command == "version":
                got_version = True
                user_agent_len, pos = read_varint(body, 80)
                self.start_height = struct.unpack_from("<i", body, pos + user_agent_len)[0]
                self.send("verack")
            elif command == "verack":
                got_verack = True

    # -- requests ------------------------------------------------------------
    def get_headers(self, locator: list[bytes]) -> list[bytes]:
        """Up to 2,000 raw 80-byte headers following the first locator hash the peer knows."""
        payload = struct.pack("<I", PROTOCOL_VERSION) + varint(len(locator)) + b"".join(locator) + bytes(32)
        self.send("getheaders", payload)
        body = self.wait_for("headers")
        count, pos = read_varint(body, 0)
        headers = []
        for _ in range(count):
            headers.append(body[pos:pos + 80])
            _, pos = read_varint(body, pos + 80)  # transaction count, always 0
        return headers

    def get_blocks(self, hashes: list[bytes]) -> dict[bytes, bytes]:
        """Raw blocks by hash (internal byte order). Returns them keyed by hash."""
        inventory = b"".join(struct.pack("<I", 2) + h for h in hashes)  # MSG_BLOCK
        self.send("getdata", varint(len(hashes)) + inventory)
        blocks: dict[bytes, bytes] = {}
        end = time.time() + 120
        while len(blocks) < len(hashes):
            if time.time() > end:
                raise TimeoutError(f"{self.host} did not send all blocks")
            command, payload = self.receive()
            if command == "block":
                blocks[sha256d(payload[:80])] = payload
            elif command == "notfound":
                raise LookupError(f"{self.host} does not have a requested block")
        return blocks

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


def connect(attempts: int = 12, exclude: set[str] | None = None) -> Peer:
    last_error: Exception | None = None
    for host, port in discover_peers():
        if exclude and host in exclude:
            continue
        try:
            return Peer(host, port)
        except (OSError, TimeoutError, ConnectionError) as error:
            last_error = error
            attempts -= 1
            if attempts == 0:
                break
    raise ConnectionError(f"could not reach any Bitcoin peer: {last_error}")

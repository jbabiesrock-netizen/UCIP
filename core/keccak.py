"""Keccak-256, dependency-free.

Ethereum uses the *original* Keccak submission, which pads with 0x01. The
finalised SHA3-256 standard pads with 0x06 and therefore produces a different
digest for the same input. `hashlib.sha3_256` is NOT a substitute.

Why this module exists
----------------------
Function selectors used to be obtained by asking the RPC node to hash the
signature for us (`web3_sha3`). That is a legacy, non-standard method: Monad
does not implement it, and it has been deprecated on geth. A selector is a
compile-time constant of the protocol, not a property of the network, so it
must never depend on the node being reachable or being generous.

Everything here is pure Python with no third-party imports, so it works
identically on every chain and inside tests with no network at all.
"""

from __future__ import annotations

_MASK = (1 << 64) - 1

# Round constants for the iota step, one per of the 24 permutation rounds.
_ROUND_CONSTANTS = (
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
)

# Rotation offsets for the rho step, indexed [x][y].
_ROTATION_OFFSETS = (
    (0, 36, 3, 41, 18),
    (1, 44, 10, 45, 2),
    (62, 6, 43, 15, 61),
    (28, 55, 25, 21, 56),
    (27, 20, 39, 8, 14),
)

_RATE_BYTES = 136  # 1088-bit rate for a 256-bit output
_DIGEST_BYTES = 32


def _rotl(value: int, shift: int) -> int:
    shift %= 64
    if shift == 0:
        return value & _MASK
    return ((value << shift) | (value >> (64 - shift))) & _MASK


def _permute(state: list[list[int]]) -> None:
    """Apply Keccak-f[1600] in place. `state` is indexed [x][y]."""
    for round_constant in _ROUND_CONSTANTS:
        # theta
        columns = [
            state[x][0] ^ state[x][1] ^ state[x][2] ^ state[x][3] ^ state[x][4]
            for x in range(5)
        ]
        deltas = [
            columns[(x - 1) % 5] ^ _rotl(columns[(x + 1) % 5], 1)
            for x in range(5)
        ]
        for x in range(5):
            for y in range(5):
                state[x][y] ^= deltas[x]

        # rho and pi
        rotated = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                rotated[y][(2 * x + 3 * y) % 5] = _rotl(
                    state[x][y], _ROTATION_OFFSETS[x][y]
                )

        # chi
        for x in range(5):
            for y in range(5):
                state[x][y] = rotated[x][y] ^ (
                    (~rotated[(x + 1) % 5][y]) & rotated[(x + 2) % 5][y]
                )

        # iota
        state[0][0] ^= round_constant


def keccak256(data: bytes) -> bytes:
    """Return the 32-byte Keccak-256 digest of `data`."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError(f"keccak256 expects bytes, got {type(data).__name__}")

    state = [[0] * 5 for _ in range(5)]

    # Pad: 0x01, then zeros, then 0x80 in the final byte of the block.
    padded = bytearray(data)
    padded.append(0x01)
    while len(padded) % _RATE_BYTES != 0:
        padded.append(0x00)
    padded[-1] |= 0x80

    for offset in range(0, len(padded), _RATE_BYTES):
        block = padded[offset:offset + _RATE_BYTES]
        for lane_index in range(_RATE_BYTES // 8):
            lane = int.from_bytes(block[lane_index * 8:(lane_index + 1) * 8], "little")
            state[lane_index % 5][lane_index // 5] ^= lane
        _permute(state)

    digest = bytearray()
    for lane_index in range(_DIGEST_BYTES // 8):
        digest += state[lane_index % 5][lane_index // 5].to_bytes(8, "little")
    return bytes(digest)


def function_selector(signature: str) -> str:
    """Return the 4-byte selector for a function signature, as 0x-prefixed hex.

    >>> function_selector("getUserAccountData(address)")
    '0xbf92857c'
    """
    if not isinstance(signature, str):
        raise TypeError(f"signature must be a str, got {type(signature).__name__}")
    if not signature or "(" not in signature:
        raise ValueError(f"not a function signature: {signature!r}")
    return "0x" + keccak256(signature.encode("ascii"))[:4].hex()


def event_topic(signature: str) -> str:
    """Return the 32-byte topic0 for an event signature, as 0x-prefixed hex.

    >>> event_topic("Transfer(address,address,uint256)")[:10]
    '0xddf252ad'
    """
    if not isinstance(signature, str):
        raise TypeError(f"signature must be a str, got {type(signature).__name__}")
    if not signature or "(" not in signature:
        raise ValueError(f"not an event signature: {signature!r}")
    return "0x" + keccak256(signature.encode("ascii")).hex()

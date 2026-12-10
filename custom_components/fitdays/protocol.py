"""Decode ICOMON AAA-series manufacturer advertisements."""

from dataclasses import dataclass

from .const import MANUFACTURER_ID


@dataclass(frozen=True, slots=True)
class Weight:
    grams: int
    settled: bool


@dataclass(frozen=True, slots=True)
class Impedance:
    ohms: int
    algorithm_code: int


def manufacturer_payload(raw: bytes | None, merged: dict[int, bytes]) -> bytes:
    """Extract this packet's payload when the Bluetooth backend provides raw data."""
    if raw is None:
        return merged.get(MANUFACTURER_ID, b"")
    offset = 0
    company = MANUFACTURER_ID.to_bytes(2, "little")
    while offset < len(raw):
        size = raw[offset]
        end = offset + size + 1
        if size == 0 or end > len(raw):
            break
        if raw[offset + 1 : offset + 4] == b"\xff" + company and size >= 3:
            return raw[offset + 4 : end]
        offset = end
    return b""


def decode(address: str, payload: bytes) -> Weight | Impedance | None:
    """Decode a weight or impedance frame whose checksum and address match."""
    if len(payload) < 12 or payload[:6] != bytes.fromhex(address.replace(":", ""))[::-1]:
        return None

    data = bytes(byte ^ (MANUFACTURER_ID >> 8) for byte in payload[6:12])
    if sum(data[:5]) & 0x1F != data[5] & 0x1F:
        return None

    if data[4] == 0xAD:
        return Weight(int.from_bytes(data[:4], "big") & 0x3FFFF, bool(data[0] & 0x80))
    if data[4] == 0xA6:
        return Impedance(int.from_bytes(data[:2], "big"), data[3])
    return None

"""Write phase observations without serializing a filtered ranking view over the source."""
from __future__ import annotations

import json
import math
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from memory_remains.atomic_publication import hash_memory_content
from memory_remains.consolidation._util import write_json_atomic
from memory_remains.consolidation.store import _phase_signal_is_expired, normalize_phase_signal_entry


def _unique_fields(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("Duplicate fields in phase signal store.")
    return record


def _integer(token: str) -> int:
    if token == "-0":
        raise ValueError("Unsupported signed integer zero in phase signal store.")
    return int(token)


def _decimal(token: str) -> float:
    # Writing the document also rewrites host metadata. Allow changes to
    # insignificant trailing zeros only when the numeric value survives.
    value = float(token)
    try:
        if math.isfinite(value) and Decimal(str(value)) == Decimal(token):
            return value
    except InvalidOperation:
        # A JSON exponent can exceed Decimal's representable range.
        pass
    raise ValueError("Unsupported number in phase signal store.")


@dataclass
class PhaseSignalDocument:
    """A writable snapshot. Only a missing file may start empty."""

    path: Path
    data: dict[str, Any]
    digest: str

    @classmethod
    def read(cls, path: Path) -> PhaseSignalDocument:
        if path.is_symlink():
            raise ValueError(f"Refusing to update symlinked phase signals: {path}")
        try:
            original = path.read_bytes()
        except FileNotFoundError:
            return cls(path, {"version": 1, "entries": {}}, hash_memory_content(b""))
        data = json.loads(
            original.decode("utf-8"), object_pairs_hook=_unique_fields,
            parse_int=_integer, parse_float=_decimal, parse_constant=_decimal,
        )
        if (not isinstance(data, dict) or not isinstance(data.get("entries"), dict)
                or not all(isinstance(row, dict) for row in data["entries"].values())):
            raise ValueError("Short-term phase signal store does not contain readable entries.")
        return cls(path, data, hash_memory_content(original))

    @property
    def entries(self) -> dict[str, dict]:
        return self.data["entries"]

    def matching_slots(self, keys: set[str]) -> list[str]:
        """Select every physical alias of a logical key regardless of age."""
        from memory_remains.consolidation.store_normalization import phase_signal_key

        return [slot for slot, row in self.entries.items() if phase_signal_key(slot, row) in keys]

    def publish(self, updated_at: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.data["updatedAt"] = updated_at
        write_json_atomic(self.path, self.data, expected_hash=self.digest)


def record_phase_signals(
    path: Path, keys: Iterable[str], phase: str, now_ms: int, now_iso: str, *,
    known_keys: Collection[str] | None = None,
) -> int:
    """Reopen after host callbacks under the workspace lock, retaining unrelated row fields.

    Managed sweeps keep positive signals for known recalls and count each key once.
    The standalone API counts every occurrence and uses its own 30-day expiration policy.
    """
    from memory_remains.consolidation.store_normalization import phase_signal_items

    document = PhaseSignalDocument.read(path)
    managed = known_keys is not None
    entries = document.entries
    active: dict[str, tuple[str, dict]] = {}
    for slot, key, row in phase_signal_items(entries):
        positive = row["lightHits"] > 0 or row["remHits"] > 0
        if known_keys is not None:
            if key not in known_keys or not positive:
                del entries[slot]
                continue
        elif _phase_signal_is_expired(row, now_ms):
            del entries[slot]
            continue
        # The last positive alias in ranking order supplies the current counters.
        if positive or key not in active:
            active[key] = slot, row

    changed = 0
    for key in dict.fromkeys(keys) if managed else keys:
        if not key or (known_keys is not None and key not in known_keys):
            continue
        if key in active:
            slot, row = active[key]
        else:
            # A different logical key can already own this physical map slot.
            slot = key
            suffix = 0
            while slot in entries:
                suffix += 1
                slot = f"{key}#{suffix}"
            row = {"key": key, "lightHits": 0, "remHits": 0}
            active[key] = slot, row
        if not managed:
            row.update(normalize_phase_signal_entry(key, row))
            row["updatedAt"] = now_iso
        if phase == "considered":
            if not (row["lightHits"] or row["remHits"]):
                continue
            row["lastRemConsideredAt"] = now_iso
        else:
            count, stamp = ("lightHits", "lastLightAt") if phase == "light" else ("remHits", "lastRemAt")
            row[count] = min(9999, row[count] + 1) if managed else row[count] + 1
            row[stamp] = now_iso
        entries[slot] = row
        changed += 1
    if changed or managed:
        document.publish(now_iso)
    return changed

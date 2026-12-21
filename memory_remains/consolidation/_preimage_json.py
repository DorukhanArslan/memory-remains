"""Edit selected backup fields without round-tripping other JSON tokens through Python values."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from itertools import chain
from pathlib import Path
from typing import Any

from memory_remains.atomic_publication import MemoryWriteConflictError, hash_memory_content
from memory_remains.bootstrap._js import js_json_stringify

_SPACE = re.compile(r"[ \t\r\n]*")
_ESCAPE = re.compile(r"\\(?:u000[aA]|.)")
_EMPTY = '{"version":1,"entries":[]}\n'


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise MemoryWriteConflictError("Duplicate object names make the backup ambiguous")
    return result


def _invalid_number(_token: str) -> None:
    raise ValueError("Invalid JSON constant")


# Numbers are opaque here. Keep even extremely large tokens out of int/float conversion.
_DECODER = json.JSONDecoder(
    object_pairs_hook=_unique,
    parse_constant=_invalid_number,
    parse_float=lambda _: None,
    parse_int=lambda _: None,
)


def _members(
    text: str, start: int, *, locate: str | None = None
) -> Iterator[tuple[str | None, int, int]]:
    """Find the immediate value spans of an already validated object or array."""
    index = _SPACE.match(text, start + 1).end()
    while text[index] not in "]}":
        name = None
        if text[start] == "{":
            name, index = _DECODER.raw_decode(text, index)
            colon = _SPACE.match(text, index).end()
            index = _SPACE.match(text, colon + 1).end()
            # Locating the entries array needs only its opening bracket.
            # Avoid materializing a full second copy of all snapshots.
            if name == locate:
                yield name, index, index
                return
        _, end = _DECODER.raw_decode(text, index)
        yield name, index, end
        index = _SPACE.match(text, end).end()
        if text[index] == ",":
            index = _SPACE.match(text, index + 1).end()


def _lines(text: str, start: int, end: int, wanted: set[int]) -> dict[int, int]:
    # Consume each escape as one token. In particular, an escaped backslash
    # followed by 'n' is literal text, not a row boundary.
    boundaries = (
        m.end()
        for m in _ESCAPE.finditer(text, start + 1, end - 1)
        if m[0] in (r"\n", r"\u000a", r"\u000A")
    )
    positions = chain((start + 1,), boundaries, (end - 1,))
    return {i: pos for i, pos in enumerate(positions) if i in wanted}


def _managed_snapshot(item: Any) -> bool:
    """Only complete, dated snapshots with a matching digest can expire."""
    if not isinstance(item, dict):
        return False
    created, content, digest = (item.get(k) for k in ("createdAt", "content", "contentHash"))
    if not isinstance(content, str) or not isinstance(digest, str):
        return False
    if not isinstance(created, str) or not created.endswith("Z"):
        return False
    try:
        stamp = datetime.fromisoformat(created)
    except ValueError:
        return False
    if stamp.isoformat(timespec="milliseconds").replace("+00:00", "Z") != created:
        return False
    # Original Python backups used surrogatepass. Forget uses Node's UTF-8 projection.
    return digest == sha256(content.encode("utf-8", "surrogatepass")).hexdigest() or (
        digest == hash_memory_content(content)
    )


@dataclass
class PreimageDocument:
    text: str
    digest: str
    entries: list[Any]

    def _slots(self) -> tuple[int, list[tuple[int, int]]]:
        root = _SPACE.match(self.text).end()
        array = next(
            i for key, i, _ in _members(self.text, root, locate="entries") if key == "entries"
        )
        return array, [(i, j) for _, i, j in _members(self.text, array)]

    def scrubbed(self, updated: list[Any], edits: dict[int, list[tuple[int, int, str]]]) -> bytes:
        """Apply the same whole-row edits as the preview inside the original string tokens."""
        _, slots = self._slots()
        changes: list[tuple[int, int, str]] = []
        for slot, rows in edits.items():
            start, end = slots[slot]
            fields = {name: (i, j) for name, i, j in _members(self.text, start)}
            wanted = {index for first, following, _ in rows for index in (first, following)}
            lines = _lines(self.text, *fields["content"], wanted)
            for first, following, replacement in rows:
                changes.append(
                    (lines[first], lines[following], js_json_stringify(replacement)[1:-1])
                )
            digest = js_json_stringify(updated[slot]["contentHash"])
            if "contentHash" in fields:
                changes.append((*fields["contentHash"], digest))
            else:
                changes.append((end - 1, end - 1, ',"contentHash":' + digest))
        parts = []
        pos = 0
        for start, end, replacement in sorted(changes):
            parts.extend((self.text[pos:start], replacement))
            pos = end
        parts.append(self.text[pos:])
        return "".join(parts).encode("utf-8")

    def rotate(self, entry: dict[str, str], limit: int) -> tuple[bytes, list[dict[str, Any]]]:
        """Rotate recognized snapshots in date order and keep opaque array members in place."""
        array, slots = self._slots()
        managed = [i for i, item in enumerate(self.entries) if _managed_snapshot(item)]
        # Reuse the original token on a repeat so extension fields survive.
        items = [*self.entries, entry]
        candidates = list(managed)
        if not any(entry.items() <= items[i].items() for i in managed):
            candidates.append(len(slots))
        kept = iter(sorted(candidates, key=lambda i: items[i]["createdAt"])[-limit:])
        positions = set(managed)
        order = []
        for i in range(len(slots)):
            if i not in positions:
                order.append(i)
            elif (index := next(kept, None)) is not None:
                order.append(index)
        order.extend(kept)

        parts = [self.text[: slots[0][0] if slots else array + 1]]
        for i, index in enumerate(order):
            if i:
                parts.append(self.text[slots[i - 1][1] : slots[i][0]] if i < len(slots) else ",")
            if index == len(slots):
                parts.append(js_json_stringify(entry))
            else:
                start, end = slots[index]
                parts.append(self.text[start:end])
        parts.append(self.text[slots[-1][1] if slots else array + 1 :])
        return "".join(parts).encode("utf-8"), [
            items[i] for i in order if isinstance(items[i], dict)
        ]


def read_preimage_document(path: Path, *, for_append: bool = False) -> PreimageDocument | None:
    """Refuse ambiguous edits and never replace an unreadable file with an empty store."""
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8")
        data = _DECODER.decode(text)
        if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
            raise ValueError("Invalid backup document")
    except FileNotFoundError:
        return PreimageDocument(_EMPTY, hash_memory_content(b""), []) if for_append else None
    except (OSError, ValueError, RecursionError) as error:
        if for_append:
            raise MemoryWriteConflictError("Cannot safely append to unreadable backups") from error
        return None
    return PreimageDocument(text, hash_memory_content(raw), data["entries"])

"""Plan a DREAMS.md edit without rewriting the bytes of surviving blocks."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from memory_remains.bootstrap._js import JS_SPACE, js_trim, js_trim_end
from memory_remains.consolidation.session_backfill import session_backfill_entry_key
from memory_remains.current_time import _EN_US_MONTHS
from memory_remains.runtime_identity import PROMOTION_MARKER_PREFIXES

_START = "<!-- openclaw:dreaming:diary:start -->"
_END = "<!-- openclaw:dreaming:diary:end -->"
_MARKER = re.compile(
    r"<!-- openclaw:dreaming:backfill-entry day=([0-9]{4}-[0-9]{2}-[0-9]{2})(?: source=([^<>]+))? -->"
)
_SESSION_LABELS = {
    "What Happened",
    "Reflections",
    "Candidates",
    "Possible Lasting Updates",
    "1. No grounded facts were extracted.",
    "1. No grounded reflections emerged from this note yet.",
}
_PROMOTION = re.compile(
    r"<!-- (?:"
    + "|".join(map(re.escape, PROMOTION_MARKER_PREFIXES))
    + r")(memory:session-backfill:[a-f0-9]{64}) -->"
)
_DATE = rf"\*(?:{'|'.join(_EN_US_MONTHS)}) [0-9]{{1,2}}, [0-9]{{4}}"
_NARRATIVE = re.compile(_DATE + r"(?:, | at )[0-9]{1,2}:[0-9]{2} [AP]M(?: [^*]+)?\*")
DiaryMode = Literal["remove", "replace", "preserve", "dedupe"]


@dataclass(frozen=True)
class DiaryEdit:
    content: bytes | None
    removed: int
    written: int


def _split(text: str) -> tuple[str, list[str], str, str]:
    """Locate real, top-level Markdown boundaries, then slice the original lines."""
    from markdown_it import MarkdownIt

    if text.count(_START) != 1 or text.count(_END) != 1 or re.search(r"\r(?!\n)", text):
        raise ValueError("Ambiguous dream diary")
    rows = text.split("\n")
    markers = {}
    separators = []
    for token in MarkdownIt("commonmark").disable("inline").parse(text.removeprefix("\ufeff")):
        if not token.map or token.level:
            continue
        start, end = token.map
        if token.type == "html_block" and token.content.rstrip("\n") in (_START, _END):
            markers[token.content.rstrip("\n")] = start
        # With no intervening blank line CommonMark reads --- as a Setext underline.
        # Other thematic breaks terminate ownership but cannot begin an imported block.
        if token.type == "hr" or (token.type == "heading_open" and token.markup == "-"):
            separators.append(end - 1)

    if _START not in markers or _END not in markers or markers[_START] >= markers[_END]:
        raise ValueError("Ambiguous dream diary")
    first, last = markers[_START], markers[_END]
    cuts = [n for n in separators if first < n < last] + [last]
    prefix = "\n".join(rows[: cuts[0]]) + "\n"
    blocks = ["\n".join(rows[i:j]) + "\n" for i, j in zip(cuts, cuts[1:])]
    newline = "\r\n" if rows[first].endswith("\r") else "\n"
    return prefix, blocks, "\n".join(rows[last:]), newline


def _label(iso_day: str) -> str:
    day = date.fromisoformat(iso_day)
    if iso_day != day.isoformat():
        raise ValueError("Expected a canonical ISO day")
    return f"*{_EN_US_MONTHS[day.month - 1]} {day.day}, {day.year}*"


def _fingerprint(block: str) -> tuple[str, ...]:
    """OpenClaw's normalized date and visible lines, independent of the source path."""
    stamp = ""
    body = []
    for raw in block.split("\n")[1:]:
        line = js_trim(raw)
        if not line or line.startswith(("#", "<!--")):
            continue
        if not stamp and len(line) > 2 and line.startswith("*") and line.endswith("*"):
            stamp = re.sub(JS_SPACE + "+", " ", js_trim(line[1:-1]))
        else:
            body.append(line)
    return stamp, *body


def _session_source(source: str) -> bool:
    return bool(
        {"session-corpus", "sessions"}.intersection(source.lower().replace("\\", "/").split("/"))
    )


def _session_lineage(day: str, lines: list[str]) -> tuple[str, ...]:
    """Every session-derived line except generated labels must still match its marker."""
    remaining = iter(lines)
    lineage = []
    for line in remaining:
        if line in _SESSION_LABELS or re.fullmatch(
            r"Session backfill found [1-9][0-9]* trusted candidates?\.", line
        ):
            continue
        marker = _PROMOTION.fullmatch(line)
        claim = next(remaining, None)
        if not marker or not claim or marker[1] != session_backfill_entry_key(day, claim):
            raise ValueError("Edited session backfill diary content")
        lineage.append(line)
    return tuple(lineage)


def _plain_body(lines: list[str]) -> bool:
    """Do not absorb embedded markup or inject a second block through a new entry."""
    return all(
        "<!--" not in line
        and not js_trim(line).startswith(("#", "```", "~~~", "<"))
        and js_trim(line) != "---"
        and not re.match(_DATE, js_trim(line))
        for line in lines
    )


def _addition(item: Mapping) -> str:
    if not isinstance(item, Mapping) or not isinstance(item.get("isoDay"), str):
        raise ValueError("Missing backfill diary day")
    day = item["isoDay"]
    source = item.get("sourcePath", "")
    if not isinstance(source, str) or re.search(r"[<>\r\n]", source) or _session_source(source):
        raise ValueError("Invalid backfill diary source")
    lines = item.get("bodyLines")
    if (
        not isinstance(lines, Sequence)
        or isinstance(lines, str)
        or any(not isinstance(line, str) or "\r" in line for line in lines)
    ):
        raise ValueError("Invalid backfill diary lines")
    body = js_trim("\n".join(js_trim_end(line) for line in lines))
    if not body:
        raise ValueError("Empty backfill diary body")
    if not _plain_body(body.split("\n")):
        raise ValueError("Ambiguous backfill diary body")
    attr = f" source={source}" if source else ""
    marker = f"<!-- openclaw:dreaming:backfill-entry day={day}{attr} -->"
    return f"---\n\n{_label(day)}\n\n{marker}\n\n{body}\n"


def edit_diary(
    existing: bytes | None,
    *,
    mode: DiaryMode,
    entries: Sequence[Mapping] = (),
) -> DiaryEdit:
    """Remove or replace marked blocks, append unseen entries or dedupe explicitly."""
    if mode not in ("remove", "replace", "preserve", "dedupe"):
        raise ValueError("Invalid diary mode")
    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
        raise ValueError("Expected a sequence of diary entries")
    if entries and mode not in ("replace", "preserve"):
        raise ValueError("Unexpected diary entries")
    text = (existing or b"").decode("utf-8")
    if _START not in text and _END not in text:
        if not entries:
            return DiaryEdit(existing, 0, 0)
        newline = "\r\n" if "\r\n" in text else "\n"
        bom = "\ufeff" if text.startswith("\ufeff") else ""
        text = text.removeprefix(bom)
        prefix = bom + "# Dream Diary" + newline * 2 + _START + newline
        suffix = _END + newline + (newline + text if text else "")
        blocks: list[str] = []
    else:
        prefix, blocks, suffix, newline = _split(text)

    kept = []
    fingerprints = set()
    seen = set()
    narratives = set()
    for block in blocks:
        if not block.startswith(("---\n", "---\r\n")):
            kept.append(block)
            continue
        fingerprint = _fingerprint(block)
        lines = [s for s in block.replace("\r\n", "\n").split("\n")[1:] if js_trim(s)]
        marker = _MARKER.fullmatch(lines[1]) if len(lines) >= 2 else None
        if marker and mode != "preserve":
            if re.sub(JS_SPACE + "+", " ", lines[0]) != _label(marker[1]):
                raise ValueError("Mismatched backfill diary date")
            lineage: tuple[str, ...] = ()
            if _session_source(marker[2] or "") or any(_PROMOTION.fullmatch(s) for s in lines[2:]):
                lineage = _session_lineage(marker[1], lines[2:])
            elif not _plain_body(lines[2:]):
                raise ValueError("Ambiguous backfill diary body")
            if mode in ("remove", "replace") or (fingerprint, lineage) in seen:
                continue
            seen.add((fingerprint, lineage))
        elif (
            mode == "dedupe" and lines and _NARRATIVE.fullmatch(lines[0]) and _plain_body(lines[1:])
        ):
            # Never collapse distinct handwritten notes which normalize to the same quote.
            raw = block.rstrip("\r\n")
            if raw in narratives:
                continue
            narratives.add(raw)
        fingerprints.add(fingerprint)
        kept.append(block)

    appended = []
    for item in entries:
        addition = _addition(item)
        fingerprint = _fingerprint(addition)
        if mode == "preserve" and fingerprint in fingerprints:
            continue
        fingerprints.add(fingerprint)
        appended.append(addition.replace("\n", newline))

    updated = prefix + "".join(kept)
    if appended:
        if kept and not updated.endswith(("\n\n", "\n\r\n")):
            updated += newline
        updated += newline.join(appended)
    updated += suffix
    # A malformed addition must never hide another entry or the section end.
    if appended and len(_split(updated)[1]) != len(kept) + len(appended):
        raise ValueError("Ambiguous diary block boundaries")
    content = updated.encode("utf-8")
    if content == existing:
        return DiaryEdit(existing, 0, 0)
    return DiaryEdit(content, len(blocks) - len(kept), len(appended))

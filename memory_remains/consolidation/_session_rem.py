"""Grounded REM for the single virtual Session transcript section of a backfill.

Port of OpenClaw's rem-evidence.ts at ba32dcf00f. Every input row already has
a citation and occupies one line. The fixed title is non-generic and transient.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from memory_remains.bootstrap._js import utf16_len
from memory_remains.consolidation._util import normalize_snippet

_HEADER = "## Session transcript\n\n"
_CITATION = re.compile(r"^\[[^\]\r\n]+#L[0-9]+\] ")


def _signal(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{pattern})\b", re.ASCII | re.IGNORECASE)


_MEMORY = _signal(
    r"always use|prefers?|preference|preferences|standing rule|rule:|use .* calendar|durable|"
    r"remember"
)
_BUILD = _signal(
    r"set up|setup|created|built|rewrite|rewrote|implemented|installed|configured|added|"
    r"updated|exported|documented"
)
_INCIDENT = _signal(
    r"fail(?:ed|ing)?|error|issue|problem|auth|expired|broken|unable|missing|required|"
    r"root cause|consecutive failures?"
)
_LOGISTICS = _signal(
    r"visitor|arriv(?:e|al|ing)|flight|calendar|reservation|schedule|coordinate|travel|pickup"
)
_TASK = _signal(
    r"reminder|task|to-?do|action item|next step|need to|follow up|respond to|call\b|check\b"
)
_ROUTING = _signal(
    r"categor(?:ize|ized|ization)|route|routing|workflow|processor|read later|auto-implement|"
    r"codex|razor"
)
_OPERATOR_RULE = _signal(r"learned:|rule:|always [a-z]")
_EXTERNALIZATION = _signal(
    r"obsidian|memory|tracker|notes captured|committed to memory|updated .*md|documented|"
    r"file comparison table"
)
_RETRY = _signal(
    r"repeat(?:ed|edly)?|again|retry|root cause|third attempt|fourth|fifth|"
    r"consecutive failures?"
)
_PERSON_PATTERN = _signal(
    r"relationship|who:|patterns?:|failure modes?:|best stance:|space|boundaries|timing|"
    r"family quick reference"
)
_SITUATIONAL = _signal(
    r"hotel|address|phone|reservation|check-?in|check-?out|flight|arrival|departure|terminal|"
    r"price shown|invoice|pending items|screenshot|butler"
)
_PERSISTENCE = _signal(
    r"always|preference|prefers?|standing rule|best stance|failure modes?|key patterns?|"
    r"relationship|who:|important .* keep track|people in .* life|partner|wife|husband|"
    r"boyfriend|girlfriend"
)
_TRANSIENT = _signal(
    r"today|this session|in progress|installed|booked|confirmed|pending|status:|action pending|"
    r"open items?|next steps?|issue:|diagnostics|screenshot|source file|insight files|thread\b|"
    r"ticket|price shown|calendar fix|cron fixes|security audit|updates? this session|bought:|"
    r"order\b"
)
_METADATA_HEAVY = _signal(
    r"address|phone|email|website|google maps|source file|insight files|conversation id|"
    r"thread has|order\b|reservation\b|price\b|cost\b|ticket|uuid|url:|model:|workspace:|"
    r"bindings:|accountid|config change|path:"
)
_PROJECT_META = _signal(
    r"strategy|audit|discussion|research|topic|candidate|north star|pipeline|data dump|export|"
    r"draft|insights? draft|weekly|analysis|findings"
)
_PROCESS_FRAME = _signal(
    r"dossier|registry|cadence|framework|facts,\s*timeline|open loops|next actions|"
    r"auto preference rollups?|insights? draft created"
)
_TOOLING_META = _signal(
    r"cli|tool|tools\.md|agents\.md|sessionssend|subagents?|spawn|tmux|xurl|bird|codex exec|"
    r"interactive codex"
)
_TRAVEL_DECISION = _signal(
    r"routing|cabin|business class|trip brief|departure|arrival|hotel|reservation|tickets?|"
    r"show tonight|cheaper alternatives?|venue timing"
)
_STABLE_PERSON = _signal(
    r"partner|wife|husband|boyfriend|girlfriend|relationship interest|lives in"
)
_EXPLICIT_PREFERENCE = _signal(
    r"explicitly|wants?|does not want|don't want|default .* should|should default to|likes?|"
    r"dislikes?|treat .* as|prefers?"
)
_MONITORING = _signal(
    r"heartbeat|ariston|collect-temps|low pressure|exit code|invalid[_-]?grant|token expired|"
    r"token revoked|warning/error|warning|alert(?:ing)?|checkpoint at|"
    r"daily note file already existed|header creation|local time verified|"
    r"calendar access failed|gmail .* failed|no proactive .* sent|silent log only|"
    r"gateway restarted successfully|still no response|no reply yet|blocked\b|passkey|"
    r"credential|password in bws|working correctly|catchup completed"
)
_SPECIFICITY = re.compile(
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b|€|\$\d|→|\b\d{1,2}:\d{2}\b|\+\d{6,}",
    re.ASCII | re.IGNORECASE,
)
_BOILERPLATE = tuple(
    re.compile(rf"\b{phrase}[^.;]*[.;]? *", re.ASCII | re.IGNORECASE)
    for phrase in ("local time verified", "daily note file already existed", "header creation")
)


@dataclass(frozen=True)
class _Item:
    text: str
    refs: tuple[str, ...]
    score: float = 0

    @property
    def lean(self) -> str:
        if self.score >= 4:
            return "likely_durable"
        if self.score <= 0.25 or _SITUATIONAL.search(self.text) or _TRANSIENT.search(self.text):
            return "likely_situational"
        return "unclear"


def _snippets(rel_path: str, rows: list[str]) -> tuple[list[_Item], dict[str, tuple[str, str]]]:
    snippets = []
    citations = {}
    for line, raw in enumerate(rows, 3):
        citation = _CITATION.match(raw)
        if not citation:
            continue
        text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", raw[citation.end() :])
        text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
        # Score the stripped prefix as upstream does. Restoring "#L" too soon
        # would turn IDs such as "prefer" into standalone memory signals.
        prefix = re.sub(r"[`*_~>#]", "", citation[0])
        text = normalize_snippet(prefix + re.sub(r"[`*_~>#]", "", text))
        if utf16_len(text) < 10:
            continue
        ref = f"{rel_path}:{line}"
        citations[ref] = (prefix, citation[0])
        snippets.append(_Item(text, (ref,)))
    # A repeated row still contributes a source if two IDs differ only in case.
    return _coalesce(snippets, fold_case=True), citations


def _summary_score(item: _Item) -> float:
    score = 1.0
    for signal, weight in (
        (_MEMORY, 2.2),
        (_BUILD, 1.2),
        (_INCIDENT, 1.2),
        (_LOGISTICS, 0.9),
        (_ROUTING, 1.4),
        (_EXTERNALIZATION, 1.1),
        (_RETRY, 0.9),
    ):
        if signal.search(item.text):
            score += weight
    if _TASK.search(item.text) and not _BUILD.search(item.text):
        score -= 0.8
    return score + 0.25


def _candidate_score(text: str) -> float:
    memory = _MEMORY.search(text)
    person = _STABLE_PERSON.search(text)
    # Keep the original floating-point addition order at the selection thresholds.
    score = 0.0
    for signal, weight in (
        (_PERSISTENCE, 3.2),
        (_MEMORY, 2.4),
        (_EXPLICIT_PREFERENCE, 1.8),
        (_PERSON_PATTERN, 2.3),
        (_OPERATOR_RULE, 1.6),
        (_STABLE_PERSON, 1.5),
        (_METADATA_HEAVY, -2.4),
        (_PROJECT_META, -2.2),
        (_PROCESS_FRAME, -2.4),
        (_TOOLING_META, 0 if person else -2.1),
        (_MONITORING, 0 if memory else -4.2),
        (_TRAVEL_DECISION, -2.6),
        (_SPECIFICITY, 0 if person else -1.2),
        (_SITUATIONAL, -2.8),
        (_TRANSIENT, -2),
        (_INCIDENT, -1.6),
        (_TASK, -1.2),
        (_LOGISTICS, 0 if memory else -1.4),
        (_BUILD, 0 if memory else -0.8),
    ):
        if weight and signal.search(text):
            score += weight
    score -= 1.2  # The heading "Session transcript" always triggers the transient title rule.
    return score - 0.8 if "/" in text else score


def _split(text: str, separator: str) -> list[str]:
    """Split only outside parenthesized and bracketed text."""
    parts = []
    start = round_depth = square_depth = 0
    for index, char in enumerate(text):
        if char == "(":
            round_depth += 1
        elif char == ")":
            round_depth = max(0, round_depth - 1)
        elif char == "[":
            square_depth += 1
        elif char == "]":
            square_depth = max(0, square_depth - 1)
        elif char == separator and not round_depth and not square_depth:
            parts.append(text[start:index].strip(" "))
            start = index + 1
            if separator == ",":
                break
    parts.append(text[start:].strip(" "))
    return parts


def _claims(text: str) -> list[str]:
    claims = []
    for part in _split(normalize_snippet(text), ";"):
        if not part:
            continue
        subject = re.match(r"(.+?(?:—|–| - )) *(.+)$", part)
        if subject:
            pieces = _split(subject[2], ",")
            if len(pieces) == 2 and utf16_len(pieces[0]) >= 3 and utf16_len(pieces[1]) >= 6:
                claims.extend(f"{subject[1].rstrip(' ')} {piece}" for piece in pieces)
                continue
        claims.append(part)
    return list(dict.fromkeys(claims))[:3]


def _best(items: list[_Item], score: Callable[[_Item], float], limit: int) -> list[_Item]:
    """Select the strongest snippets, then restore their original line order."""
    order = sorted(range(len(items)), key=lambda i: -score(items[i]))
    return [items[i] for i in sorted(order[:limit])]


def _coalesce(items: list[_Item], *, fold_case: bool = False) -> list[_Item]:
    groups: dict[str, list[_Item]] = {}
    for item in items:
        key = item.text.lower() if fold_case else item.text
        groups.setdefault(key, []).append(item)
    return [
        _Item(group[0].text, tuple(dict.fromkeys(_refs(group))), group[0].score)
        for group in groups.values()
    ]


def _facts_and_candidates(snippets: list[_Item]) -> tuple[list[_Item], list[_Item]]:
    eligible = []
    durable = (_MEMORY, _PERSISTENCE, _EXPLICIT_PREFERENCE, _STABLE_PERSON, _PERSON_PATTERN)
    for item in snippets:
        text = item.text
        if _MONITORING.search(text):
            for pattern in _BOILERPLATE:
                text = pattern.sub("", text)
            text = text.strip(" ")
            if _MONITORING.search(text) and not any(pattern.search(text) for pattern in durable):
                continue
        elif _STABLE_PERSON.search(text):
            text = re.split(r"(?<=[.?!]) +", text, maxsplit=1)[0]
        if utf16_len(text) >= 18:
            eligible.append(_Item(text, item.refs, _candidate_score(text)))

    def fact_score(item: _Item) -> float:
        return item.score + (0.6 if _MEMORY.search(item.text) else 0)

    facts = [item for item in _best(eligible, fact_score, 2) if fact_score(item) >= 1.4]
    facts.sort(key=lambda item: -item.score)

    # A durable claim may occur inside an otherwise transient message.
    groups = []
    for item in eligible:
        claims = [
            _Item(text, item.refs, item.score if text == item.text else _candidate_score(text))
            for text in _claims(item.text)
        ]
        score = max([item.score, *(claim.score for claim in claims)])
        if score >= 1.8:
            groups.append((score, claims))
    selected = sorted(range(len(groups)), key=lambda i: -groups[i][0])[:2]
    candidates = [
        claim
        for index in sorted(selected)
        for claim in groups[index][1]
        if utf16_len(claim.text) >= 12 and claim.score >= 1.8
    ]
    return _coalesce(facts, fold_case=True), _coalesce(candidates)


def _refs(items: list[_Item]) -> tuple[str, ...]:
    return tuple(ref for item in items for ref in item.refs)


def _reflections(
    snippets: list[_Item],
    facts: list[_Item],
    implications: list[_Item],
    file_ref: str,
) -> list[_Item]:
    def count(signal: re.Pattern[str]) -> int:
        return sum(1 for item in snippets if signal.search(item.text))

    def evidence(*signals: re.Pattern[str]) -> tuple[str, ...]:
        # A section-level inference belongs to the matching rows, even when none
        # survived the summary cap. Unrelated top facts cannot establish ownership.
        return _refs([row for row in snippets if any(s.search(row.text) for s in signals)])

    reflections = []
    if not facts:
        return [
            _Item(
                "This day reads mostly as monitoring and operational state, not as durable memory. "
                "It should be treated as current-state exhaust unless a clearer rule or preference appears.",
                (file_ref,),
            )
        ]
    if implications:
        reflections.append(
            _Item(
                "A stable rule or preference was stated explicitly, which suggests operating choices "
                "are being made legible instead of left implicit.",
                _refs(implications),
            )
        )
    people = [fact for fact in facts if _STABLE_PERSON.search(fact.text)]
    builds = count(_BUILD)
    incidents = count(_INCIDENT)
    if len(people) >= 2:
        reflections.append(
            _Item(
                "More than one active relationship thread appears in the same day, which means "
                "person-memory matters operationally: who each person is should be kept separate "
                "from the transient date or venue details attached to them.",
                _refs(people),
            )
        )
    else:
        if count(_ROUTING) >= 2 and builds >= incidents:
            reflections.append(
                _Item(
                    "The strongest pattern here is a preference for converting messy inbound "
                    "information into routed workflows with different downstream actions, instead "
                    "of handling each case manually.",
                    evidence(_ROUTING),
                )
            )
        if count(_EXTERNALIZATION) >= 2:
            reflections.append(
                _Item(
                    "Important context tends to get externalized quickly into notes, trackers, or "
                    "memory surfaces, which suggests a preference for explicit systems over "
                    "holding context informally.",
                    evidence(_EXTERNALIZATION),
                )
            )
        if builds >= 2 and any(_BUILD.search(fact.text) for fact in facts):
            reflections.append(
                _Item(
                    "The day leaned toward building operator infrastructure, which suggests the "
                    "interaction is often used to reshape the system around recurring needs rather "
                    "than just complete isolated tasks.",
                    evidence(_BUILD),
                )
            )
    if incidents >= 2:
        repeated = count(_RETRY) >= 2
        reflections.append(
            _Item(
                "When something breaks repeatedly, the response is systematic: retries, root-cause "
                "narrowing, and preserving enough state to resume once the blocker is fixed."
                if repeated
                else "A meaningful share of the day went into friction, and the interaction pattern "
                "looks pragmatic rather than emotional: diagnose the blocker, preserve state, and move on.",
                evidence(_INCIDENT, _RETRY) if repeated else evidence(_INCIDENT),
            )
        )
    if len(people) < 2 and count(_LOGISTICS) >= 2 and any(_LOGISTICS.search(f.text) for f in facts):
        reflections.append(
            _Item(
                "Personal logistics and operating-system work are being managed in the same surface, "
                "which suggests a preference for one integrated control plane rather than separate "
                "personal and technical loops.",
                evidence(_LOGISTICS),
            )
        )
    if not reflections and count(_TASK) >= 3:
        reflections.append(
            _Item(
                "The raw note is mostly task and current-state material, so it should not be "
                "over-read as memory.",
                (file_ref,),
            )
        )
    return reflections[: len(facts) + 1]


def render_session_rem(
    rel_path: str,
    content: str,
    format_item: Callable[[str, Sequence[str]], str],
) -> str | None:
    """Render a virtual transcript and pass *all* sources to the diary marker writer."""
    if not content.startswith(_HEADER):
        return None
    rows = content[len(_HEADER) :].rstrip("\n").split("\n")
    snippets, citations = _snippets(rel_path, rows)
    if not snippets:
        return None

    def display(item: _Item, *, shared: bool = False) -> str:
        # Preserve the exact spelling for Forget. A mixed summary uses only
        # virtual refs so no single source can appear to own a shared quotation.
        citation = citations.get(item.refs[0])
        if not citation or not item.text.startswith(citation[0]):
            return item.text
        stripped, original = citation
        prefix = "" if shared or len(item.refs) > 1 else original
        return prefix + item.text[len(stripped) :]

    selected = _best(snippets, _summary_score, 3)
    summary_refs = _refs(selected)
    parts = [display(item, shared=len(selected) > 1) for item in selected]
    body = "; ".join(parts[:2]) + "; and " + parts[2] if len(parts) == 3 else " and ".join(parts)
    facts, candidates = _facts_and_candidates(snippets)
    if not facts and sum(1 for item in snippets if _MONITORING.search(item.text)) < 3:
        facts.append(_Item(f"Session transcript: {body}", summary_refs))

    ranked = sorted(candidates, key=lambda item: -item.score)
    implications = [item for item in ranked if item.lean == "likely_durable"][:3]
    if not implications:
        implications = [item for item in ranked if item.lean == "unclear" and item.score >= 2.2][:3]
    if not implications and (
        any(_MEMORY.search(item.text) for item in snippets) or _OPERATOR_RULE.search(body)
    ):
        implications.append(_Item(body, summary_refs))

    reflections = _reflections(snippets, facts, implications, f"{rel_path}:1-{len(rows) + 2}")
    lean_rank = {"likely_durable": 0, "unclear": 1, "likely_situational": 2}
    visible = sorted(ranked, key=lambda item: lean_rank[item.lean])[:4]

    def render(item: _Item, prefix: str) -> str:
        line = f"{prefix} {display(item)} [{', '.join(item.refs[:3])}]"
        return format_item(line, item.refs)

    lines = ["## What Happened"]
    if facts:
        lines.extend(render(item, f"{index}.") for index, item in enumerate(facts, 1))
    else:
        lines.append("1. No grounded facts were extracted.")
    lines.extend(["", "## Reflections"])
    if reflections:
        lines.extend(render(item, f"{index}.") for index, item in enumerate(reflections, 1))
    else:
        lines.append("1. No grounded reflections emerged from this note yet.")
    if visible:
        lines.extend(["", "## Candidates"])
        lines.extend(render(item, f"- [{item.lean}]") for item in visible)
    if implications:
        lines.extend(["", "## Possible Lasting Updates"])
        lines.extend(render(item, "-") for item in implications)
    return "\n".join(lines)

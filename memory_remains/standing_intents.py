"""Store event-conditioned reminders and claim the ones that fit the next user prompt."""

from collections.abc import Callable, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
import json
import math
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from memory_remains._icu import is_letter_or_number, lowercase, normalize_nfc, script_name
from memory_remains._js_date import date_parse_profile, js_date_parse
from memory_remains.bootstrap._js import js_trim, utf16_len
from memory_remains.runtime_identity import (
    MEMORY_REMAINS_RUNTIME_IDENTITY,
    OPENCLAW_COMPAT_RUNTIME_IDENTITY,
    RuntimeIdentity,
)

_STATUSES = ("pending", "armed", "fired", "done", "cancelled", "expired")
_DAY = 86_400_000


@dataclass(frozen=True)
class IntentAudience:
    """Authenticated identities from the host for one conversation."""

    provider: str
    sender_id: str
    conversation_id: str = ""
    account_id: str = "default"

    def __post_init__(self):
        for field in ("provider", "sender_id", "conversation_id", "account_id"):
            value = getattr(self, field)
            if not isinstance(value, str):
                raise TypeError(f"{field} must be a string")
            object.__setattr__(self, field, js_trim(value))
        object.__setattr__(self, "provider", lowercase(self.provider))
        object.__setattr__(self, "account_id", self.account_id or "default")
        if not self.provider or not self.sender_id or self.sender_id.lower() == "unknown":
            raise ValueError("Standing intents require an authenticated channel and sender")

    def sender_scope(self):
        return json.dumps([self.provider, self.account_id, self.sender_id])

    def channel_scope(self, scope):
        if scope == "anywhere":
            return None
        identity = self.provider if scope == "channel" else self.conversation_id
        if not identity:
            raise ValueError("A conversation-scoped reminder requires a conversation identity")
        return json.dumps([scope, self.provider, self.account_id, identity])


def _terms(text):
    normalized = normalize_nfc(lowercase(text))
    return "".join(c if c in "_-" or is_letter_or_number(c) else " " for c in normalized).split()


def _unspaced(text):
    return any(script_name(c) in (b"Hani", b"Hira", b"Kana", b"Hang") for c in text)


def _matches_keyword(keyword, normalized, terms):
    words = _terms(keyword)
    return bool(words) and all(w in normalized if _unspaced(w) else w in terms for w in words)


def _required(value, field, limit):
    text = js_trim(value) if isinstance(value, str) else ""
    if not text or utf16_len(text) > limit:
        raise ValueError(f"{field} requires 1 to {limit} characters")
    return text


def _limit(value, field, minimum):
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or not minimum <= value <= 2**53 - 1:
        raise ValueError(f"Invalid {field}")
    return value


def _millisecond_fraction(match: re.Match[str]) -> str:
    # V8's date scanner keeps nine significant digits and caps the scale at nine.
    digits = match[1]
    if len(digits) > 9:
        digits = digits.lstrip("0")[:9].zfill(9)
    return "." + digits[:3]


def _openclaw_expiry(value: str) -> float:
    """Parse calendar timestamps with the pin's day rollover and local wall-clock rules."""
    if date_parse_profile(value) != "calendar":
        return math.nan
    date, _, clock = value.upper().replace(" ", "T").partition("T")
    # Reject date-only offsets and zero fields before the JS engine can try a legacy date.
    if not re.fullmatch(r"(?:[+-]\d{6}|\d{4})(?:-(?!00)\d{2}(?:-(?!00)\d{2})?)?Z?", date):
        return math.nan
    if not clock:
        return js_date_parse(date)

    # The pin truncates sub-millisecond digits, but 24:00 must be exactly midnight.
    if clock.startswith("24:00:00.") and re.match(r"24:00:00\.\d*[1-9]", clock):
        return math.nan
    clock = re.sub(r"\.(\d+)", _millisecond_fraction, clock)
    stamp = f"{date}T{clock}"
    if re.search(r"[Z+-]", clock):
        return js_date_parse(stamp)

    # Normalize the calendar first. The OS resolves local DST gaps and overlaps.
    wall = js_date_parse(stamp + "Z")
    if not math.isfinite(wall):
        return math.nan
    seconds, ms = divmod(int(wall), 1000)
    local = datetime.fromtimestamp(seconds, UTC).replace(tzinfo=None)
    return int(local.timestamp()) * 1000 + ms


def _parse_expiry(value, now, identity):
    compat = identity == OPENCLAW_COMPAT_RUNTIME_IDENTITY
    if compat and not isinstance(value, str):
        raise ValueError("expiresAt must be an ISO 8601 timestamp")
    error = "expiresAt must be a future ISO 8601 timestamp"
    try:
        if compat:
            parsed = _openclaw_expiry(value)
        else:
            end = datetime.fromisoformat(value)
            parsed = (end if end.tzinfo else end.replace(tzinfo=UTC)).timestamp() * 1000
    except (TypeError, ValueError, OverflowError, OSError) as exc:
        raise ValueError(error) from exc
    if not math.isfinite(parsed) or int(parsed) <= now:
        raise ValueError(error)
    return int(parsed)


def _public(row):
    return {
        **json.loads(row["details"]),
        "status": row["status"],
        "fireCount": row["fires"],
        "lastFiredAt": row["last_fired"],
    }


def _match_candidate(row, audience):
    """A persisted reminder must still have a known creator before spending a fire."""
    if not isinstance(row["creator"], str):
        return None
    try:
        identity = json.loads(row["creator"])
        if not isinstance(identity, list) or len(identity) != 3:
            return None
        if not all(isinstance(value, str) and value and value == js_trim(value) for value in identity):
            return None
        provider, account, sender = identity
        if sender.lower() == "unknown":
            return None
        # SQL has already matched any bound channel and sender to this audience.
        # Shared, anywhere reminders need not have been created by the recipient.
        if row["channel"] is not None or row["sender"] is not None:
            if (provider, account) != (audience.provider, audience.account_id):
                return None
        if row["sender"] is not None and sender != audience.sender_id:
            return None
        record = _public(row)
        if record["creatorSender"] != sender or record["id"] != row["id"]:
            return None
        # A missing SQL binding must not widen a restricted reminder.
        scope = record["scope"]
        if scope not in ("anywhere", "channel", "conversation"):
            return None
        channel = audience.channel_scope(scope)
        if row["channel"] != channel or record["channelScope"] != (json.loads(channel)[-1] if channel else None):
            return None
        if record["senderScope"] != (sender if row["sender"] is not None else None):
            return None
    except (KeyError, TypeError, ValueError, RecursionError):
        return None
    return record


def render_standing_intents(intents):
    if not intents:
        return ""
    lines = []
    for record in intents:
        day = datetime.fromtimestamp(record["createdAt"] / 1000, UTC).date()
        lines.append(f"Standing intent (created {day}): {record['description']}")
    return "<standing_intents>\n" + "\n".join(lines) + "\n</standing_intents>"


class StandingIntentStore:
    def __init__(
        self,
        path: Path,
        agent_id: str,
        *,
        runtime_identity: RuntimeIdentity = MEMORY_REMAINS_RUNTIME_IDENTITY,
    ):
        self._identity = runtime_identity
        self.path = path
        self.agent = agent_id

    @contextmanager
    def _transaction(self, audience, now, *, create=False):
        if not isinstance(audience, IntentAudience):
            raise TypeError("Standing intents require an authenticated audience")
        if not create and not self.path.exists():
            yield None, None
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            # A competing writer can hold the lock across expiry or cooldown. Sample
            # the host clock once for both lifecycle transitions and the fire claim.
            if callable(now):
                now = now()
            if create:
                db.execute("""CREATE TABLE IF NOT EXISTS intents (
                    id TEXT PRIMARY KEY, agent TEXT NOT NULL, creator TEXT NOT NULL,
                    channel TEXT, sender TEXT, created INTEGER NOT NULL, expires INTEGER NOT NULL,
                    status TEXT NOT NULL, fires INTEGER NOT NULL DEFAULT 0, last_fired INTEGER,
                    cooldown INTEGER NOT NULL, max_fires INTEGER NOT NULL, details TEXT NOT NULL)""")
                db.execute(
                    "CREATE INDEX IF NOT EXISTS active_intents ON intents(agent,status,created,id)"
                )
                db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS intent_terms USING fts5(keywords)")
            db.execute(
                """UPDATE intents SET status='expired'
                WHERE agent=? AND status IN ('pending','armed','fired') AND expires<=?""",
                (self.agent, now),
            )
            db.execute(
                """UPDATE intents SET status='armed' WHERE agent=? AND status='fired'
                AND last_fired + cooldown * 1000 <= ? AND fires < max_fires""",
                (self.agent, now),
            )
            yield db, now

    def create(self, params: Mapping, audience: IntentAudience, session_id: str, now: int):
        scope = params.get("scope", "channel")
        sender_scope = params.get("senderScope", "sender")
        if scope not in ("conversation", "channel", "anywhere") or sender_scope not in (
            "sender",
            "anyone",
        ):
            raise ValueError("Invalid standing intent scope")
        description = _required(params.get("description"), "description", 500)
        raw = params.get("triggerKeywords")
        if not isinstance(raw, list) or not raw:
            raise ValueError("triggerKeywords must be a non-empty string array")
        keywords = list(
            dict.fromkeys(lowercase(_required(k, "triggerKeywords entry", 120)) for k in raw)
        )
        if len(keywords) > 24:
            raise ValueError("triggerKeywords must contain at most 24 entries")
        expires = now + 90 * _DAY
        if "expiresAt" in params:
            expires = _parse_expiry(params["expiresAt"], now, self._identity)
        max_fires = _limit(params.get("maxFires", 3), "maxFires", 1)
        cooldown = _limit(params.get("cooldownSeconds", 86400), "cooldownSeconds", 0)
        channel = audience.channel_scope(scope)
        creator = audience.sender_scope()
        sender = creator if sender_scope == "sender" else None
        ident = str(uuid4())
        record = {
            "id": ident,
            "description": description,
            "triggerKeywords": keywords,
            "triggerEmbedding": None,
            "scope": scope,
            "channelScope": json.loads(channel)[-1] if channel else None,
            "senderScope": audience.sender_id if sender else None,
            "creatorSender": audience.sender_id,
            "createdAt": now,
            "expiresAt": expires,
            "maxFires": max_fires,
            "cooldownSeconds": cooldown,
            "sourceSessionId": session_id,
        }
        with self._transaction(audience, now, create=True) as (db, _):
            row = db.execute(
                """INSERT INTO intents (id,agent,creator,channel,sender,created,expires,status,
                                cooldown,max_fires,details) VALUES (?,?,?,?,?,?,?,'armed',?,?,?)""",
                (
                    ident,
                    self.agent,
                    creator,
                    channel,
                    sender,
                    now,
                    expires,
                    cooldown,
                    max_fires,
                    json.dumps(record),
                ),
            )
            db.execute(
                "INSERT INTO intent_terms(rowid,keywords) VALUES (?,?)",
                (row.lastrowid, json.dumps(keywords, ensure_ascii=False)),
            )
        return {**record, "status": "armed", "fireCount": 0, "lastFiredAt": None}

    def list(self, audience, now, status=None):
        if status is not None and status not in _STATUSES:
            raise ValueError("Invalid standing intent status")
        with self._transaction(audience, now) as (db, _):
            if db is None:
                return []
            return [
                _public(r)
                for r in db.execute(
                    """SELECT * FROM intents WHERE agent=?
                       AND (? IS NULL OR status=?) ORDER BY created,id""",
                    (self.agent, status, status),
                )
            ]

    def cancel(self, ident, audience, now):
        ident = _required(ident, "id", 200)
        with self._transaction(audience, now) as (db, _):
            if db is None:
                return None
            row = db.execute(
                """UPDATE intents SET status='cancelled' WHERE id=? AND agent=?
                AND status IN ('armed','pending','fired') RETURNING *""",
                (ident, self.agent),
            ).fetchone()
            return _public(row) if row is not None else None

    def match(self, prompt, audience, now: int | Callable[[], int]):
        normalized = normalize_nfc(lowercase(prompt))
        terms = set(_terms(normalized))
        if not terms:
            return []
        channels = [
            audience.channel_scope("channel"),
            audience.channel_scope("conversation") if audience.conversation_id else None,
        ]
        query = """SELECT i.* FROM intents AS i WHERE i.agent=? AND i.status='armed' AND i.creator IS NOT NULL AND
                   (i.channel IS NULL OR i.channel IN (?,?)) AND (i.sender IS NULL OR i.sender=?)"""
        args = (self.agent, *channels, audience.sender_scope())
        fts = " OR ".join('"' + term + '"' for term in sorted(terms))
        lanes = [
            (
                " AND i.rowid IN (SELECT rowid FROM intent_terms WHERE intent_terms MATCH ?)",
                (*args, fts),
            )
        ]
        if _unspaced(normalized):
            lanes.append(("", args))
        selected = []
        with self._transaction(audience, now) as (db, now):
            if db is None:
                return []
            remaining = 256
            for clause, params in lanes:
                for r in db.execute(
                    query + clause + " ORDER BY i.created,i.id LIMIT ?", (*params, remaining)
                ):
                    remaining -= 1
                    record = _match_candidate(r, audience)
                    if record is None:
                        continue
                    if not any(
                        _matches_keyword(k, normalized, terms) for k in record["triggerKeywords"]
                    ):
                        continue
                    record["fireCount"] += 1
                    record["lastFiredAt"] = now
                    record["status"] = (
                        "done" if record["fireCount"] >= record["maxFires"] else "fired"
                    )
                    if utf16_len(render_standing_intents([*selected, record])) > 1200:
                        continue
                    db.execute(
                        "UPDATE intents SET fires=?,last_fired=?,status=? WHERE id=?",
                        (record["fireCount"], now, record["status"], record["id"]),
                    )
                    selected.append(record)
                    if len(selected) == 3:
                        return selected
        return selected


def intent_tool_definition():
    return {
        "name": "intent",
        "description": "Create, list or cancel a reminder that triggers on a later user message.",
        "parameters": {
            "type": "object",
            "required": ["action"],
            "additionalProperties": False,
            "properties": {
                "action": {"type": "string", "enum": ["create", "list", "cancel"]},
                "id": {"type": "string"},
                "description": {"type": "string"},
                "triggerKeywords": {"type": "array", "items": {"type": "string"}},
                "scope": {
                    "type": "string",
                    "enum": ["conversation", "channel", "anywhere"],
                    "default": "channel",
                },
                "senderScope": {
                    "type": "string",
                    "enum": ["sender", "anyone"],
                    "default": "sender",
                },
                "expiresAt": {"type": "string"},
                "maxFires": {"type": "integer", "minimum": 1},
                "cooldownSeconds": {"type": "integer", "minimum": 0},
                "status": {"type": "string", "enum": list(_STATUSES)},
            },
        },
    }


def execute_intent(store, args, audience, session_id, now):
    action = args.get("action")
    if action == "list":
        return {"intents": store.list(audience, now, args.get("status"))}
    if action == "cancel":
        record = store.cancel(args.get("id"), audience, now)
        return {"cancelled": record is not None, "intent": record}
    if action == "create":
        record = store.create(args, audience, session_id, now)
        scope = {
            "channel": "for this channel",
            "conversation": "for this conversation",
            "anywhere": "everywhere",
        }[record["scope"]]
        return {
            "intent": record,
            "message": f"Intent is armed {scope}. The system injects the reminder automatically when it triggers. Do not deliver it early or cancel it unless the user asks.",
        }
    raise ValueError("action must be create, list, or cancel")

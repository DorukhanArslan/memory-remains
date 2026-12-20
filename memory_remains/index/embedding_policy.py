"""Provider dispatch policy from the original memory manager.

The provider owns embedding calculation. This module supplies the conservative
8,000-byte request budget, bounded retry profiles and ordered batch splitting.
The index owner remains responsible for accepting successful results.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from email.utils import parsedate_to_datetime
import math
from random import SystemRandom
import re
import threading
import time
from typing import Literal, NamedTuple, TypeVar

import httpx

from memory_remains.bootstrap._js import JS_SPACE, js_trim, js_utf8_encode
from memory_remains.cancellation import CancellationSignal
from memory_remains.tools.common import format_error_message

T = TypeVar("T")
R = TypeVar("R")
Profile = Literal["index", "query"]
MEMORY_EMBEDDING_BATCH_BYTES = 8_000
_MAX_SAFE_INTEGER = 2**53 - 1
_RATE_LIMIT = re.compile(r"rate[_ ]limit|too many requests|\b429\b|resource has been exhausted|tokens per day", re.I | re.ASCII)
_SERVICE = re.compile(r"\b5[0-9][0-9]\b|cloudflare", re.I | re.ASCII)
_TRANSPORT = re.compile(
    r"fetch failed|other side closed|ECONNRESET|ECONNREFUSED|ETIMEDOUT|EPIPE|UND_ERR_|socket hang up|"
    r"socket terminated|network error|read ECONN|timed out|connection (?:reset|refused|aborted|timed out)|"
    r"EHOSTUNREACH|ENETUNREACH|ECONNABORTED|EAI_AGAIN", re.I | re.ASCII,
)
_WATCHDOG = re.compile(r"^memory embeddings batch timed out\b", re.I | re.ASCII)
_SPLIT = re.compile(
    r"request_headers_too_large|request header fields too large|other side closed|ECONNRESET|EPIPE|UND_ERR_SOCKET|"
    r"socket hang up|socket terminated|read ECONN|connection (?:reset|aborted)|"
    r"too many tokens overall,?\s*split into more batches".replace(r"\s", JS_SPACE),
    re.I | re.ASCII,
)
# A per-input token limit cannot be fixed by sending fewer inputs. Match only
# explicit batch item counts, including both forms of Zhipu's error.
_ITEM_LIMIT = re.compile(
    r"\bembeddings api input limit exceeded:\s*max\s+(\d+)\s*,\s*got\s+\d+\b|"
    r"\bembeddings max input length is\s+(\d+(?:\.\d+)?)\b|"
    r"\bbatch size is invalid,?\s+it should not be larger than\s+(\d+(?:\.\d+)?)\b|"
    r"\binput array max\s+(\d+)(?=\s*(?:[\"'}]|$))|"
    r"input\s*\u6570\u7ec4\u6700\u5927\u4e0d\u5f97\u8d85\u8fc7\s*(\d+)\s*\u6761".replace(r"\s", JS_SPACE),
    re.I | re.ASCII,
)


def _positive_cap(value: object) -> int | None:
    if type(value) in (int, float) and 0 < value <= _MAX_SAFE_INTEGER and int(value) == value:
        return int(value)
    return None


def _item_limit(message: str) -> int | None:
    limit = None
    for match in _ITEM_LIMIT.finditer(message):
        value = _positive_cap(float(next(part for part in match.groups() if part is not None)))
        if value is None or (limit is not None and limit != value):
            return None
        limit = value
    return limit


def build_memory_embedding_batches(items: Sequence[T], text: Callable[[T], str],
                                    max_bytes: int = MEMORY_EMBEDDING_BATCH_BYTES) -> list[list[T]]:
    batches: list[list[T]] = []
    current: list[T] = []
    size = 0
    for item in items:
        estimate = len(js_utf8_encode(text(item)))
        if current and size + estimate > max_bytes:
            batches.append(current)
            current, size = [], 0
        current.append(item)
        size += estimate
    if current:
        batches.append(current)
    return batches


def is_splittable_memory_embedding_batch_error(message: str) -> bool:
    return bool(_WATCHDOG.match(message) or _SPLIT.search(message) or _ITEM_LIMIT.search(message))


def _retry_after_ms(value: str) -> int | None:
    value = value.strip()
    if not value:
        return None
    if re.fullmatch(r"[0-9]+", value):
        seconds = float(value)
        return int(seconds) * 1000 if seconds <= _MAX_SAFE_INTEGER // 1000 else None
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is not None:
            return max(0, math.ceil((date.timestamp() - time.time()) * 1000))
    except (ValueError, OverflowError, OSError):
        pass
    return None


class _Failure(NamedTuple):
    message: str
    status: int | None
    hint: int | None
    terminal: bool


def _failure(error: Exception) -> _Failure:
    """Use provider diagnostics privately, preserving the original public exception."""
    if getattr(error, "code", None) == "INVALID_EMBEDDING_RESPONSE":
        return _Failure("", None, None, True)
    response = getattr(error, "response", None)
    status = next((
        int(value) for value in (getattr(error, "status", None), getattr(error, "statusCode", None),
                                 getattr(response, "status_code", None))
        if type(value) in (int, float) and 0 <= value <= _MAX_SAFE_INTEGER and int(value) == value
    ), None)
    codes = [getattr(error, attr, None) for attr in ("errorCode", "code", "errorType")]
    hint = getattr(error, "retryAfterMs", None)
    message = getattr(error, "embeddingErrorMessage", None)
    if not isinstance(message, str):
        message = format_error_message(error)
    body = getattr(error, "errorBody", None)
    if isinstance(response, httpx.Response):
        if hint is None:
            hint = _retry_after_ms(response.headers.get("Retry-After", ""))
        # Keep diagnostics bounded. The HTTP exception already owns the response.
        try:
            content = response.content
        except httpx.ResponseNotRead:
            content = b""
        if 0 < len(content) <= 8192:
            body = content.decode("utf-8", errors="replace")
            try:
                payload = response.json()
            except (ValueError, RecursionError):
                payload = None
            if isinstance(payload, dict):
                detail = payload.get("error", payload)
                if isinstance(detail, dict):
                    codes.extend((detail.get("code"), detail.get("type")))
                    if isinstance(detail.get("message"), str):
                        # A generic JSON detail can accompany a specific HTTP reason.
                        message = detail["message"] + "\n" + message
    if isinstance(body, str) and body:
        message += "\n" + body
    hint = (int(hint) if type(hint) in (int, float)
            and 0 <= hint <= _MAX_SAFE_INTEGER and int(hint) == hint else None)
    permanent = any(isinstance(code, str) and js_trim(code).lower() in {
        "quota_exceeded", "insufficient_quota",
    } for code in codes)
    return _Failure(message, status, hint, (permanent and hint is None) or status in (401, 402, 403))


def _retry_budget(profile: Profile, error: Exception) -> tuple[int, int, int, int | None] | None:
    message, status, hint, terminal = _failure(error)
    if terminal or _WATCHDOG.match(message):
        return None
    short = (3, 500, 8_000, None)
    rate = (5, 5_000, 60_000, hint) if profile == "index" else (3, 500, 8_000, hint)
    if status == 429:
        return rate
    if status is not None:
        return short if 500 <= status <= 599 else None
    if _TRANSPORT.search(message):
        return short
    if is_splittable_memory_embedding_batch_error(message):
        return None
    if _RATE_LIMIT.search(message):
        return rate
    return short if _SERVICE.search(message) else None


def _wait(delay_ms: float, signal: CancellationSignal | None) -> None:
    if signal is None:
        time.sleep(delay_ms / 1_000)
        return
    event = threading.Event()
    remove = signal.add_listener(event.set)
    try:
        event.wait(delay_ms / 1_000)
        signal.throw_if_aborted()
    finally:
        remove()


def run_memory_embedding_retry_loop(run: Callable[[], R], *, profile: Profile,
                                     signal: CancellationSignal | None = None,
                                     wait_for_retry: Callable[[float], None] | None = None,
                                     random: Callable[[], float] | None = None) -> R:
    if profile not in {"index", "query"}:
        raise ValueError("An index or query embedding retry profile is required")
    remaining_wait = math.inf if profile == "index" else 8_000
    sleep = wait_for_retry or (lambda delay: _wait(delay, signal))
    draw = random or SystemRandom().random
    errors: list[Exception] = []
    for attempt in range(1, 6 if profile == "index" else 4):
        if signal is not None:
            signal.throw_if_aborted()
        try:
            return run()
        except Exception as error:
            errors.append(error)
            budget = _retry_budget(profile, error)
            if signal is not None and signal.aborted:
                raise
            if budget is None or attempt >= budget[0]:
                if len(errors) > 1:
                    try:
                        error._memory_embedding_attempt_errors = tuple(errors)
                    except (AttributeError, TypeError):
                        pass
                raise
            _, base, cap, hint = budget
            delay_cap = 60_000 if profile == "index" else 8_000
            delay = max(500, hint) if hint is not None else max(500, min(cap, base * 2**(attempt - 1)))
            delay = min(delay, delay_cap)
            positive = hint is not None and hint <= delay_cap
            fraction = draw()
            delay = math.ceil(delay * (1 + fraction * .2)) if positive else math.floor(delay * (1 + (fraction * 2 - 1) * .2) + .5)
            delay = min(max(delay, 500), delay_cap)
            bounded = min(delay, remaining_wait)
            remaining_wait -= bounded
            sleep(bounded)
    raise AssertionError("The embedding retry loop exhausted without an outcome")


def run_memory_embedding_batch_retry_with_split(
    items: list[T],
    run: Callable[[list[T]], list[R]],
    *,
    on_success: Callable[[list[T], list[R]], None],
    max_inputs_per_request: int | None = None,
    signal: CancellationSignal | None = None,
) -> list[R]:
    """Dispatch in input order and admit each independently validated slice once."""
    cap = _positive_cap(max_inputs_per_request)
    pending = [items]
    output = []
    while pending:
        if signal is not None:
            signal.throw_if_aborted()
        batch = pending.pop()
        if cap is not None and len(batch) > cap:
            size = cap
        else:
            try:
                result = run_memory_embedding_retry_loop(
                    lambda: run(batch), profile="index", signal=signal,
                )
            except Exception as error:
                if signal is not None:
                    signal.throw_if_aborted()
                failure = _failure(error)
                if len(batch) <= 1 or failure.terminal or failure.status == 429:
                    raise
                # HTTP 431 can also arrive with a custom or empty reason phrase.
                if failure.status != 431 and not is_splittable_memory_embedding_batch_error(failure.message):
                    raise
                size = _item_limit(failure.message)
                if size is None or size >= len(batch):
                    size = math.ceil(len(batch) / 2)
            else:
                if signal is not None:
                    signal.throw_if_aborted()
                on_success(batch, result)
                output.extend(result)
                continue
        # Use a stack to avoid recursion even if a provider keeps lowering its limit.
        pending.extend(batch[i:i + size] for i in reversed(range(0, len(batch), size)))
    return output

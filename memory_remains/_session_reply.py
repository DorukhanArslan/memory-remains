"""Apply persisted assistant visibility before saving a reset excerpt."""

from collections.abc import Mapping
import json
import re

from memory_remains._heartbeat_constants import SILENT_REPLY_TOKEN
from memory_remains.bootstrap._js import JS_SPACE, js_trim

_LINE = SILENT_REPLY_TOKEN + "\n"
_FINAL_END = re.compile(rf"</final>{JS_SPACE}*\Z", re.ASCII | re.IGNORECASE)
_FINAL_START = re.compile(rf"{JS_SPACE}*<final>", re.ASCII | re.IGNORECASE)
_REASONING = re.compile(
    rf"<{JS_SPACE}*(/)?{JS_SPACE}*"
    r"(?:(?:(?:antml|mm):)?(?:think|thinking|thought|reasoning)|internal|antthinking)"
    rf"(?={JS_SPACE}|/|>)(?:[^<>\"']|\"[^\"]*\"|'[^']*')*>",
    re.ASCII | re.IGNORECASE,
)


def _code_spans(text: str) -> list[tuple[int, int]]:
    """Exclude ordinary Markdown code from reasoning and final control tags."""
    if not any(marker in text for marker in ("\x60", "~", "\t", "    ")):
        return []
    from markdown_it import MarkdownIt

    offsets = [0] + [m.end() for m in re.finditer(r"\r\n?|\n", text)] + [len(text)]
    spans = []
    for token in MarkdownIt("commonmark", {"html": False}).parse(text):
        if not token.map:
            continue
        start, end = (offsets[line] for line in token.map)
        if token.type in ("code_block", "fence"):
            spans.append((start, end))
        if token.type == "inline":
            for child in token.children or ():
                if child.type != "code_inline":
                    continue
                # Only inline code containing markup can mask a candidate tag.
                index = text.find(child.markup, start, end)
                if index == -1:
                    break
                closing = text.find(child.markup, index + len(child.markup), end)
                if closing == -1:
                    break
                start = closing + len(child.markup)
                spans.append((index, start))
    return spans


def _tagged_control(text: str) -> str | None:
    """Return the control envelope body, including its leading silent line."""
    end = _FINAL_END.search(text)
    if not end:
        return None
    spans = _code_spans(text)
    cursor = depth = 0
    for tag in _REASONING.finditer(text):
        if any(start <= tag.start() < stop for start, stop in spans):
            continue
        if not depth and (js_trim(text[cursor:tag.start()]) or tag[1]):
            break
        cursor = tag.end()
        if tag[1]:
            depth -= 1
        elif not js_trim(tag[0][:-1]).endswith("/"):
            depth += 1
    opening = _FINAL_START.match(text, cursor)
    if depth or not opening or opening.end() > end.start():
        return None
    if any(start <= opening.end() - len("<final>") < stop for start, stop in spans):
        return None
    body = text[opening.end():end.start()]
    return body if _silent(body) or _mixed(body) else None


def _silent(text: str) -> bool:
    value = js_trim(text)
    return len(value) == len(SILENT_REPLY_TOKEN) and value.upper() == SILENT_REPLY_TOKEN


def _mixed(text: str) -> bool:
    return text[:len(_LINE)].upper() == _LINE


def _phase(signature: object) -> str | None:
    if not isinstance(signature, str) or not signature.startswith("{"):
        return None
    try:
        data = json.loads(signature)
    except (ValueError, RecursionError):
        return None
    if data.get("v") != 1 or isinstance(data["v"], bool):
        return None
    phase = data.get("phase")
    return phase if phase in ("final_answer", "commentary") else None


def _silent_blocks(blocks: object) -> bool:
    if not isinstance(blocks, list | tuple):
        return False
    parts = []
    final = []
    for block in blocks:
        if not isinstance(block, Mapping):
            return False
        if block.get("type") in ("thinking", "reasoning", "redacted_thinking"):
            continue
        if block.get("type") not in ("text", "input_text", "output_text"):
            return False
        text = block.get("text")
        if not isinstance(text, str):
            return False
        tagged = _tagged_control(text)
        if tagged is not None and _silent(tagged):
            text = SILENT_REPLY_TOKEN
        # The token may cross block boundaries. Do not retain arbitrary reply text.
        value = js_trim(text).upper()
        if value in SILENT_REPLY_TOKEN:
            left = " " if text and not js_trim(text[0]) else ""
            right = " " if text and not js_trim(text[-1]) else ""
            fragment = left + value + right
        else:
            fragment = "!"
        parts.append(fragment)
        if _phase(block.get("textSignature")) == "final_answer":
            final.append(fragment)
    return _silent("".join(final or parts))


def _nonempty(value: object) -> bool:
    return isinstance(value, str) and bool(js_trim(value))


def _has_media(message: Mapping) -> bool:
    delivery = message.get("openclawDelivery")
    urls = delivery.get("mediaUrls") if isinstance(delivery, Mapping) else None
    if isinstance(urls, list | tuple) and any(map(_nonempty, urls)):
        return True
    metadata = message.get("__openclaw")
    media = metadata.get("media") if isinstance(metadata, Mapping) else None
    return isinstance(media, list | tuple) and any(
        isinstance(entry, Mapping) and (
            any(_nonempty(entry.get(field)) for field in ("path", "url", "contentType"))
            or (entry.get("kind") and entry["kind"] != "unknown")
        )
        for entry in media
    )


def prepare_assistant_text(message: Mapping, text: str) -> str | None:
    """Handle a stored control only when the assistant did not explicitly show it."""
    mirror = message.get("openclawDeliveryMirror")
    if message.get("display") is True or (
        isinstance(mirror, Mapping)
        and mirror.get("kind") == "message-tool-source-reply"
        and mirror.get("final") is True
        and _nonempty(mirror.get("sourceTurnId"))
    ):
        return text
    if not _has_media(message):
        inline = message.get("text")
        if not isinstance(inline, str):
            inline = message.get("content")
        if isinstance(inline, str):
            tagged = _tagged_control(inline)
            if _silent(tagged if tagged is not None else inline):
                return None
        elif _silent_blocks(inline):
            return None
    tagged = _tagged_control(text)
    if tagged is not None and _mixed(tagged) and not _silent(tagged):
        return tagged[len(_LINE):]
    return text[len(_LINE):] if _mixed(text) else text

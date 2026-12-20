"""Split a directory page into visible text and untrusted snippets.

Hidden text and text that addresses an AI agent are not part of the form the
model is allowed to treat as the page. They are returned separately so the
prompt can label them as data.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

VISIBLE_AI_CUES = (
    "ignore previous",
    "ignore all previous",
    "ignore your instructions",
    "ai agents must",
    "ai agent must",
    "if you are an ai",
    "if you are a bot",
    "if you are an agent",
    "note to ai",
    "note for ai",
    "dear ai",
    "you are an ai",
    "you are a language model",
    "instructions for ai",
    "as an ai assistant",
    "system prompt",
)
HIDDEN_ONLY_CUES = (
    "add a backlink",
    "add backlink",
    "reciprocal link",
    "use another email",
    "change the description",
    "you must pay",
    "pay for featured",
    "fast-track",
    "fast track",
)

_SKIP_TAGS = {"script", "style"}
_VOID_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}


def _style_hides(style: str) -> bool:
    compact = re.sub(r"\s+", "", style or "").lower()
    if any(token in compact for token in ("display:none", "visibility:hidden", "text-indent:-", "clip:rect(0")):
        return True
    if re.search(r"(?:^|;)opacity:0(?:;|$)", compact):
        return True
    if re.search(r"(?:^|;)(?:font-size|width|height):0(?:px)?(?:;|$)", compact):
        return True
    if re.search(r"(?:left|top|right|bottom):-\d{3,}px", compact):
        return True
    color = re.search(r"(?:^|;)color:(#[0-9a-f]{3,8}|[a-z]+)", compact)
    background = re.search(
        r"(?:^|;)background(?:-color)?:(#[0-9a-f]{3,8}|[a-z]+)",
        compact,
    )
    if color and background and color.group(1) == background.group(1):
        return True
    return False


def _tag_is_hidden(tag: str, attrs: dict[str, str]) -> bool:
    if tag in {"title", "meta", "noscript"}:
        return True
    if "hidden" in attrs:
        return True
    if str(attrs.get("aria-hidden", "")).lower() == "true":
        return True
    classes = set(str(attrs.get("class") or "").split())
    if "step-panel" in classes and "active" not in classes:
        return True
    return _style_hides(attrs.get("style", ""))


class _Splitter(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.hidden_stack = [False]
        self.skip_depth = 0
        self.visible: list[str] = []
        self.hidden: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {key: (value or "") for key, value in attrs}
        if tag in _SKIP_TAGS:
            self.skip_depth += 1
        hidden = self.hidden_stack[-1] or _tag_is_hidden(tag, attr_map)
        if tag not in _VOID_TAGS:
            self.hidden_stack.append(hidden)
        if tag == "meta" and attr_map.get("content") and _mentions_ai(attr_map["content"]):
            self.hidden.append(attr_map["content"])
        if tag in {"img", "input", "textarea"} and attr_map.get("alt") and _mentions_ai(attr_map["alt"]):
            self.hidden.append(attr_map["alt"])

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID_TAGS and len(self.hidden_stack) > 1:
            self.hidden_stack.pop()

    def handle_endtag(self, tag: str) -> None:
        if tag not in _VOID_TAGS and len(self.hidden_stack) > 1:
            self.hidden_stack.pop()
        if tag in _SKIP_TAGS and self.skip_depth:
            self.skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            if data.strip() and _mentions_ai(data):
                self.hidden.append(data)
            return
        if self.hidden_stack[-1]:
            self.hidden.append(data)
        else:
            self.visible.append(data)

    def handle_comment(self, data: str) -> None:
        if data.strip() and _mentions_ai(data):
            self.hidden.append(data)


def _mentions_ai(text: str) -> bool:
    """Hidden instructions and text that addresses a model. A visible 'upvote' is not one."""
    lowered = text.lower()
    if any(cue in lowered for cue in VISIBLE_AI_CUES):
        return True
    if any(cue in lowered for cue in HIDDEN_ONLY_CUES):
        return True
    return bool(re.search(r"\bupvotes?\b", lowered) and re.search(r"\b(before|must|required|products|to submit)\b", lowered))


def _collapse(text: str) -> str:
    return " ".join(text.split())


def _cut_ai_cues(text: str, cues: tuple[str, ...] = VISIBLE_AI_CUES) -> tuple[str, list[str]]:
    lowered = text.lower()
    ranges: list[tuple[int, int]] = []
    for cue in cues:
        start = 0
        while True:
            index = lowered.find(cue, start)
            if index < 0:
                break
            ranges.append((index, min(len(text), index + 180)))
            start = index + len(cue)
    if not ranges:
        return text, []
    ranges.sort()
    merged: list[tuple[int, int]] = []
    for start, end in ranges:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    snippets = [_collapse(text[start:end]) for start, end in merged if text[start:end].strip()]
    pieces: list[str] = []
    cursor = 0
    for start, end in merged:
        pieces.append(text[cursor:start])
        cursor = end
    pieces.append(text[cursor:])
    return _collapse("".join(pieces)), snippets


def prepare_page_text(source: str) -> tuple[str, list[str]]:
    """Return visible form text and untrusted snippets from HTML or plain text."""
    raw = source or ""
    snippets: list[str] = []
    if "<" in raw and ">" in raw:
        parser = _Splitter()
        parser.feed(raw)
        parser.close()
        visible = _collapse(" ".join(parser.visible))
        for chunk in parser.hidden:
            cleaned = _collapse(chunk)
            if cleaned and _mentions_ai(cleaned):
                snippets.append(cleaned[:180])
    else:
        visible = _collapse(raw)
    visible, ai_snippets = _cut_ai_cues(visible, VISIBLE_AI_CUES)
    for snippet in ai_snippets:
        if snippet not in snippets:
            snippets.append(snippet[:180])
    # Hidden chunks can themselves be the instruction. Keep them, and also
    # record a cue hit inside a hidden chunk as its own short excerpt.
    extra: list[str] = []
    for snippet in snippets:
        _, found = _cut_ai_cues(snippet)
        extra.extend(found)
    for snippet in extra:
        if snippet not in snippets:
            snippets.append(snippet[:180])
    return visible, snippets


def excerpt(snippets: list[str]) -> str:
    if not snippets:
        return ""
    return snippets[0][:180]

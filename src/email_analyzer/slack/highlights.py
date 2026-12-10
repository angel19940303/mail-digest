"""Turn a daily report's Markdown into short, standalone Slack highlights.

Each Slack bullet stands for one report *item* (a ``####`` block), not one Markdown line,
so a tool's nested fields never use up the section's bullet budget, and every bullet
carries its own subject: ``Title (Source): takeaway``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from email_analyzer.config import AppConfig
from email_analyzer.slack.base import ReportSummary

_SECTION_HEADERS = {
    "newsletter": re.compile(r"^##\s+Newsletter\s*$", re.IGNORECASE | re.MULTILINE),
    "community": re.compile(r"^##\s+Community\s*$", re.IGNORECASE | re.MULTILINE),
    "other": re.compile(r"^##\s+Other\s*$", re.IGNORECASE | re.MULTILINE),
}

_SUBSECTION_RE = re.compile(r"^###\s+(.+?)\s*$", re.MULTILINE)
_ITEM_RE = re.compile(r"^####\s+(.+?)\s*$", re.MULTILINE)
_BULLET_RE = re.compile(r"^(?P<indent>\s*)(?:[-*]|\d+[.)])\s+(?P<text>.*)$")
# "**Label**: value" or "**Label:** value"
_FIELD_RE = re.compile(r"^\*\*(?P<label>[^*]+?)(?::\*\*|\*\*\s*:)\s*(?P<value>.*)$")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
# Em dash is the separator the prompts ask for; en dash only when there is no em dash,
# so a date range like "30 November – 6 December" stays in the title.
_HEADING_SPLIT_RES = (re.compile(r"\s+—\s+"), re.compile(r"\s+–\s+"))
_SPONSOR_RE = re.compile(r"\bsponsor(?:s|ed)?\b", re.IGNORECASE)
_SPONSOR_SUFFIX_RE = re.compile(r"\s*\([^()]*\bsponsors?\b[^()]*\)\s*$", re.IGNORECASE)
_SUBJECT_PREFIX_RE = re.compile(r"^(?:\[[^\]]*\]\s*|(?:re|fwd?|aw)\s*:\s*)+", re.IGNORECASE)
# Models sometimes keep the template's placeholder brackets: "#### [Topic] — [sender]".
_WHOLE_BRACKETS_RE = re.compile(r"^\[([^\[\]]+)\]$")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(\[`])")
_ACTION_YES_RE = re.compile(r"^yes\b[\s—–:,.\-]*", re.IGNORECASE)
_ITALIC_STUB_RE = re.compile(r"^_[^_].*_$")

_MAX_BULLET_CHARS = 300
_NESTED_INDENT = 2

_SKIP_VALUES = frozenset({"none", "n/a", "-", "_none_"})

# Labels that only group other bullets; legacy reports put the real content after them.
_CONTAINER_LABELS = frozenset(
    {
        "new tools",
        "improvements / trends",
        "highlights",
        "notable threads / announcements",
        "summary",
        "notable emails",
        "action items",
    }
)


@dataclass
class ReportItem:
    """One ``#### Title — Source`` block of a report section."""

    title: str
    source: str | None
    sponsored: bool
    fields: dict[str, str] = field(default_factory=dict)
    children: dict[str, list[str]] = field(default_factory=dict)
    first_bullet: str | None = None

    @property
    def label(self) -> str:
        if not self.source:
            return self.title
        if "(" in self.source:
            return f"{self.title} — {self.source}"
        return f"{self.title} ({self.source})"


def _clean_text(text: str) -> str:
    text = _LINK_RE.sub(r"\1", text)
    text = text.replace("**", "").replace("__", "")
    return re.sub(r"\s+", " ", text).strip()


def _normalize_key(text: str) -> str:
    return re.sub(r"\s*/\s*", " / ", _clean_text(text).lower()).rstrip(":").strip()


def _is_skip(text: str | None) -> bool:
    if not text:
        return True
    t = text.strip()
    return t.lower() in _SKIP_VALUES or bool(_ITALIC_STUB_RE.match(t))


def _sentences(text: str | None) -> list[str]:
    if not text:
        return []
    return [s.strip() for s in _SENTENCE_SPLIT_RE.split(text.strip()) if s.strip()]


def _first_sentence(text: str | None) -> str:
    parts = _sentences(text)
    return parts[0] if parts else ""


def _join_within(first: str, second: str, limit: int) -> str:
    """Join two pieces of text with a space if the result fits within ``limit``."""
    if not first:
        return second
    if not second:
        return first
    if first[-1] not in ".!?":
        first += "."
    joined = f"{first} {second}"
    return joined if len(joined) <= limit else first


def _truncate(text: str, limit: int = _MAX_BULLET_CHARS) -> str:
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    space = cut.rfind(" ")
    if space > limit // 2:
        cut = cut[:space]
    return cut.rstrip(" ,;:—–-") + "…"


def _split_sections(markdown: str) -> dict[str, str]:
    headers = sorted(
        (match.start(), match.end(), name)
        for name, pattern in _SECTION_HEADERS.items()
        if (match := pattern.search(markdown))
    )
    sections: dict[str, str] = {}
    for i, (_start, body_start, name) in enumerate(headers):
        end = headers[i + 1][0] if i + 1 < len(headers) else len(markdown)
        sections[name] = markdown[body_start:end]
    return sections


def _split_subsections(text: str) -> dict[str, str]:
    """Map lowercased ``###`` titles to their bodies; text before the first one is under ``""``."""
    matches = list(_SUBSECTION_RE.finditer(text))
    if not matches:
        return {"": text}
    subsections = {"": text[: matches[0].start()]}
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        subsections.setdefault(_normalize_key(match.group(1)), text[match.end() : end])
    return subsections


def _parse_heading(raw: str) -> tuple[str, str | None, bool]:
    heading = _clean_text(raw)
    sponsored = bool(_SPONSOR_RE.search(heading))
    parts = [heading]
    for split_re in _HEADING_SPLIT_RES:
        parts = split_re.split(heading, maxsplit=1)
        if len(parts) > 1:
            break
    title = _WHOLE_BRACKETS_RE.sub(r"\1", parts[0].strip()).strip()
    source = _WHOLE_BRACKETS_RE.sub(r"\1", parts[1].strip()).strip() if len(parts) > 1 else None

    if source:
        source = _SPONSOR_SUFFIX_RE.sub("", source).strip() or None
    else:
        title = _SPONSOR_SUFFIX_RE.sub("", title).strip() or title

    stripped = _SUBJECT_PREFIX_RE.sub("", title).strip()
    return (stripped or title), source, sponsored


def _parse_items(text: str) -> list[ReportItem]:
    matches = list(_ITEM_RE.finditer(text))
    items: list[ReportItem] = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        title, source, sponsored = _parse_heading(match.group(1))
        item = ReportItem(title=title, source=source, sponsored=sponsored)
        current_label: str | None = None

        for line in text[match.end() : end].splitlines():
            bullet = _BULLET_RE.match(line)
            if not bullet:
                continue
            content = bullet.group("text").strip()
            if len(bullet.group("indent").expandtabs(4)) >= _NESTED_INDENT:
                cleaned = _clean_text(content)
                if cleaned and not _is_skip(cleaned):
                    item.children.setdefault(current_label or "", []).append(cleaned)
                continue

            if item.first_bullet is None:
                item.first_bullet = _clean_text(content)
            field_match = _FIELD_RE.match(content)
            if field_match:
                current_label = _normalize_key(field_match.group("label"))
                value = _clean_text(field_match.group("value"))
                item.fields.setdefault(current_label, value)
            else:
                current_label = None
        items.append(item)
    return items


def _action_text(value: str | None) -> str:
    if not value or not _ACTION_YES_RE.match(value):
        return ""
    rest = _ACTION_YES_RE.sub("", value).strip()
    return f"Action: {rest}" if rest else "Action needed."


def _item_body(item: ReportItem, section: str, limit: int) -> str:
    highlight = item.fields.get("highlight")
    if not _is_skip(highlight):
        return highlight or ""

    if section == "newsletter":
        body = _join_within(
            _first_sentence(item.fields.get("what it is")),
            _first_sentence(item.fields.get("why it matters")),
            limit,
        )
    elif section == "community":
        key_point = item.fields.get("key points")
        if _is_skip(key_point):
            key_point = next(iter(item.children.get("key points", [])), "")
        body = _join_within(_first_sentence(item.fields.get("context")), key_point or "", limit)
    else:
        action = _action_text(item.fields.get("action needed"))
        body = _join_within(item.fields.get("topic") or "", action, limit)

    if body:
        return body
    if item.first_bullet and not _is_skip(item.first_bullet):
        return item.first_bullet
    return ""


def _item_lines(section: str, text: str, max_bullets: int) -> list[str]:
    items = sorted(_parse_items(text), key=lambda it: it.sponsored)
    lines: list[str] = []
    for item in items:
        if len(lines) >= max_bullets:
            break
        label = item.label
        body = _item_body(item, section, _MAX_BULLET_CHARS - len(label) - 2)
        lines.append(_truncate(f"{label}: {body}" if body else label))
    return lines


def _top_level_bullets(text: str) -> list[str]:
    found: list[str] = []
    for line in text.splitlines():
        bullet = _BULLET_RE.match(line)
        if bullet and len(bullet.group("indent").expandtabs(4)) < _NESTED_INDENT:
            found.append(bullet.group("text").strip())
    return found


def _trend_lines(text: str, max_bullets: int) -> list[str]:
    lines: list[str] = []
    for content in _top_level_bullets(text):
        if len(lines) >= max_bullets:
            break
        field_match = _FIELD_RE.match(content)
        if field_match:
            label = _clean_text(field_match.group("label"))
            value = _clean_text(field_match.group("value"))
            if _is_skip(value):
                continue
            sentences = _sentences(value)
            limit = _MAX_BULLET_CHARS - len(label) - 2
            body = _join_within(sentences[0], sentences[1] if len(sentences) > 1 else "", limit)
            lines.append(_truncate(f"{label}: {body}"))
        else:
            cleaned = _clean_text(content)
            if not _is_skip(cleaned):
                lines.append(_truncate(cleaned))
    return lines


def _paragraph_line(text: str) -> list[str]:
    paragraph = _clean_text(
        " ".join(
            line
            for line in text.splitlines()
            if line.strip() and not line.lstrip().startswith("#") and not _BULLET_RE.match(line)
        )
    )
    if _is_skip(paragraph):
        return []
    sentences = _sentences(paragraph)
    body = _join_within(sentences[0], sentences[1] if len(sentences) > 1 else "", _MAX_BULLET_CHARS)
    return [_truncate(body)]


def _list_lines(text: str, max_bullets: int) -> list[str]:
    lines: list[str] = []
    for content in _top_level_bullets(text):
        cleaned = _clean_text(content)
        if not _is_skip(cleaned):
            lines.append(_truncate(cleaned))
        if len(lines) >= max_bullets:
            break
    return lines


def _legacy_line(line: str) -> str | None:
    """Flat reports without ``####`` items: one bullet per Markdown line."""
    stripped = line.strip()
    if not stripped.startswith(("- ", "* ")):
        return None
    item = _clean_text(stripped[2:])
    if _is_skip(item):
        return None
    # Sub-header only, e.g. "- **New tools**:"
    if item.endswith(":") and ":" not in item[:-1]:
        return None
    if ": " in item:
        label, _, value = item.partition(": ")
        value = value.strip()
        if _is_skip(value):
            return None
        if _normalize_key(label) in _CONTAINER_LABELS:
            return _truncate(value)
    return _truncate(item)


def _legacy_bullets(text: str, max_bullets: int) -> list[str]:
    found: list[str] = []
    for line in text.splitlines():
        item = _legacy_line(line)
        if item:
            found.append(item)
        if len(found) >= max_bullets:
            break
    return found


def _section_bullets(section: str, text: str, max_bullets: int) -> list[str]:
    subsections = _split_subsections(text)

    def items_in(key: str) -> str:
        return subsections.get(key, text)

    if section == "newsletter":
        found = _item_lines(section, items_in("new tools"), max_bullets)
        if len(found) < max_bullets:
            found += _trend_lines(
                subsections.get("improvements / trends", ""), max_bullets - len(found)
            )
    elif section == "community":
        found = _item_lines(section, items_in("notable threads / announcements"), max_bullets)
        if not found:
            found = _paragraph_line(subsections.get("highlights", ""))
    else:
        found = _item_lines(section, items_in("notable emails"), max_bullets)
        if not found:
            found = _list_lines(subsections.get("action items", ""), max_bullets)

    return found or _legacy_bullets(text, max_bullets)


def parse_report_sections(
    markdown: str, max_bullets: int
) -> tuple[list[str], list[str], list[str]]:
    """Extract up to ``max_bullets`` standalone highlights from each report section."""
    sections = _split_sections(markdown)
    return (
        _section_bullets("newsletter", sections.get("newsletter", ""), max_bullets),
        _section_bullets("community", sections.get("community", ""), max_bullets),
        _section_bullets("other", sections.get("other", ""), max_bullets),
    )


def summary_from_markdown(
    markdown: str,
    report_date: str,
    report_path: Path | None,
    config: AppConfig,
) -> ReportSummary:
    n, c, o = parse_report_sections(markdown, config.slack.max_bullets_per_section)
    return ReportSummary(
        report_date=report_date,
        newsletter_bullets=n,
        community_bullets=c,
        other_bullets=o,
        report_path=report_path,
    )


def format_preview(summary: ReportSummary) -> str:
    """Plain-text rendering of what the Slack message will contain."""
    lines = [f"Daily Email Report — {summary.report_date}"]
    for title, bullets in (
        ("Newsletter", summary.newsletter_bullets),
        ("Community", summary.community_bullets),
        ("Other", summary.other_bullets),
    ):
        lines += ["", title]
        lines += [f"- {b}" for b in bullets] if bullets else ["_None_"]
    if summary.report_path:
        lines += ["", f"Full report: {summary.report_path.name}"]
    return "\n".join(lines)

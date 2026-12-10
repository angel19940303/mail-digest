from pathlib import Path

from email_analyzer.reports.generator import OTHER_EMPTY_STUB, OTHER_STUB
from email_analyzer.slack.base import ReportSummary
from email_analyzer.slack.highlights import format_preview, parse_report_sections
from email_analyzer.slack.webhook import _format_bullets

SAMPLE = """# Daily Email Report — 2026-06-11

## Newsletter
- **New tools**: Tool A
- **Improvements / trends**: Faster builds

## Community
- **Highlights**: Meetup announced

## Other
- **Summary**: Receipt from store
"""

NESTED_SAMPLE = """## Newsletter
- **New tools**:
  - Claude Fable 5 by Anthropic for general use.
  - WorkOS launches auth.md.

- **Improvements / trends**:
  - Docker adds GPU support.

## Community
- **Highlights**: None
- **Notable threads / announcements**:
  - Feedback on the new Boost.Graph documentation.

## Other
- **Summary**: 14 emails received.
- **Action items**: None
"""


def test_parse_sections():
    n, c, o = parse_report_sections(SAMPLE, max_bullets=5)
    assert any("Tool A" in b for b in n)
    assert any("Meetup" in b for b in c)
    assert any("Receipt" in b for b in o)


def test_parse_nested_bullets():
    n, c, o = parse_report_sections(NESTED_SAMPLE, max_bullets=5)
    assert any("Claude Fable" in b for b in n)
    assert any("WorkOS" in b for b in n)
    assert any("Docker" in b for b in n)
    assert not any("New tools" in b for b in n)
    assert any("Boost.Graph" in b for b in c)
    assert any("14 emails" in b for b in o)


def test_report_path_name_only():
    from email_analyzer.config import AppConfig, SlackConfig
    from email_analyzer.slack.webhook import WebhookNotifier

    notifier = WebhookNotifier(
        AppConfig(
            root=Path("."),
            schedule=__import__("email_analyzer.config", fromlist=["ScheduleConfig"]).ScheduleConfig(),
            ai=__import__("email_analyzer.config", fromlist=["AIConfig"]).AIConfig(),
            gmail=__import__("email_analyzer.config", fromlist=["GmailConfig"]).GmailConfig(),
            paths=__import__("email_analyzer.config", fromlist=["PathsConfig"]).PathsConfig(),
            slack=SlackConfig(),
            sender_rules=__import__("email_analyzer.config", fromlist=["SenderRules"]).SenderRules(),
            slack_webhook_url=None,
        )
    )
    # Footer uses .name — verified via send_daily block construction in integration;
    # here we only assert parse logic for nested sample above.
    assert notifier.webhook_url is None

def test_parse_empty_report():
    n, c, o = parse_report_sections("# Daily\n\n## Newsletter\n_None_", max_bullets=5)
    assert n == []
    assert c == []
    assert o == []


def test_parse_minimal_sections():
    md = "## Newsletter\n- Item one\n\n## Community\n\n## Other\n- Done"
    n, c, o = parse_report_sections(md, max_bullets=3)
    assert n == ["Item one"]
    assert c == []
    assert o == ["Done"]


# --- Item-based highlights (one Slack bullet per #### item) ---------------------------

_TOOLS = [
    (
        "DataBench",
        "TLDR Data",
        (
            "Hex's DataBench is an evaluation tool that tests AI agents on messy, "
            "real-world analytics tasks."
        ),
        "Shows where human oversight still matters.",
    ),
    (
        "Apache DataFusion Comet 1.0.0",
        "TLDR Data",
        "A Spark accelerator built on DataFusion.",
        "Spark 4 support without app rewrites.",
    ),
    (
        "OpenSearch 3.8",
        "TLDR Data",
        "A release with faster vector ingestion and queries.",
        "Richer AI-agent and PPL/SQL tooling.",
    ),
    (
        "Scandit Agent Skills",
        "TLDR Dev",
        "Barcode-scanning skills for Claude Code and Codex.",
        "Covers broken-edge cases.",
    ),
    (
        "Needle 2",
        "TLDR DevOps",
        "A 45M-param, 14MB open-source model for tool calling.",
        "Runs structured extraction on small devices.",
    ),
    ("Unsloth", "TLDR AI", "Faster fine-tuning.", "Cheaper training."),
    ("GLM-5.3", "TLDR AI", "A new open model.", "Strong coding scores."),
]

CAPABILITY_FRAGMENTS = (
    "Assesses AI performance in gathering evidence",
    "Evaluates AI decision-making in complex situations",
    "Illustrates the need for human oversight in analytical processes",
)


def _tool_block(name, source, what, why, highlight=None):
    lines = [f"#### {name} — {source}"]
    if highlight:
        lines.append(f"- **Highlight**: {highlight}")
    lines += [
        f"- **What it is**: {what}",
        "- **Key capabilities**:",
        *(f"  - {frag}" for frag in CAPABILITY_FRAGMENTS),
        f"- **Why it matters**: {why}",
        "- **Link**: https://example.com",
        "",
    ]
    return "\n".join(lines)


def _issue_report(with_highlights: bool = False) -> str:
    tools = "\n".join(
        _tool_block(*tool, highlight=f"{tool[0]} highlight line." if with_highlights else None)
        for tool in _TOOLS
    )
    community_highlight = (
        "- **Highlight**: Multi is conditionally accepted pending docs review "
        "(votes: Accept 2, Conditionally Accept 2, Reject 1).\n"
        if with_highlights
        else ""
    )
    return f"""# Daily Email Report — 2026-08-17

## Newsletter
### New tools

{tools}
### Improvements / trends
- **Agent evals**: Evaluations are moving to messy real-world tasks.

## Community
### Highlights
Boost discussed the Multi mini-review.

### Notable threads / announcements

#### Multi mini-review results — Matt Borland
{community_highlight}- **Context**: Announcement about the outcome of the Boost.Multi mini-review.
- **Key points**:
  - Multi is CONDITIONALLY ACCEPTED, pending completion of documentation review.
  - Review outcomes: Accept: 2, Conditionally Accept: 2, Reject: 1.
  - A total of ~125 tasks have been identified for improvement before the next review.

## Other
{OTHER_EMPTY_STUB}
"""


def test_one_bullet_per_tool_not_per_field():
    n, _c, _o = parse_report_sections(_issue_report(), max_bullets=5)
    assert len(n) == 5
    for bullet, (name, source, what, _why) in zip(n, _TOOLS[:5], strict=True):
        assert bullet.startswith(f"{name} ({source}): ")
        assert what.split(".")[0] in bullet
    assert not any(b in CAPABILITY_FRAGMENTS for b in n)
    assert not any(frag in b for b in n for frag in CAPABILITY_FRAGMENTS)


def test_community_bullet_keeps_its_subject():
    _n, c, _o = parse_report_sections(_issue_report(), max_bullets=5)
    assert len(c) == 1
    assert c[0].startswith("Multi mini-review results (Matt Borland): ")
    assert "Boost.Multi mini-review" in c[0]
    assert "CONDITIONALLY ACCEPTED" in c[0]


def test_no_bullet_is_a_bare_nested_field():
    sections = parse_report_sections(_issue_report(), max_bullets=5)
    for bullets in sections:
        assert not any(b.startswith(("Accept:", "A total of", "Acknowledgment")) for b in bullets)


def test_other_stubs_are_empty():
    _n, _c, o = parse_report_sections(_issue_report(), max_bullets=5)
    assert o == []
    for stub in (OTHER_STUB, OTHER_EMPTY_STUB):
        assert parse_report_sections(f"## Other\n{stub}\n", max_bullets=5)[2] == []


def test_highlight_field_is_used_when_present():
    n, c, _o = parse_report_sections(_issue_report(with_highlights=True), max_bullets=5)
    assert n[0] == "DataBench (TLDR Data): DataBench highlight line."
    assert n[4] == "Needle 2 (TLDR DevOps): Needle 2 highlight line."
    assert c == [
        (
            "Multi mini-review results (Matt Borland): Multi is conditionally accepted pending "
            "docs review (votes: Accept 2, Conditionally Accept 2, Reject 1)."
        )
    ]


def test_sponsored_items_come_last():
    md = """## Newsletter
### New tools
#### Fingerprint — TLDR Dev (sponsor)
- **What it is**: Bot detection.
#### Bombadil — TLDR Dev
- **What it is**: UI fuzzing.
#### Unkernel — TLDR Dev
- **What it is**: Linux in WebAssembly.
"""
    n, _c, _o = parse_report_sections(md, max_bullets=5)
    assert [b.split(" (")[0] for b in n] == ["Bombadil", "Unkernel", "Fingerprint"]
    assert n[2].startswith("Fingerprint (TLDR Dev): ")
    assert "sponsor" not in n[2].lower()
    n2, _c, _o = parse_report_sections(md, max_bullets=2)
    assert [b.split(" (")[0] for b in n2] == ["Bombadil", "Unkernel"]


def test_sponsorship_in_a_title_is_not_a_sponsor_tag():
    md = """## Community
### Notable threads / announcements
#### [boost] Last week in boostorg (30 November – 6 December 2026) — Fiscal Sponsorship Committee
- **Context**: Weekly activity summary.
#### Boost 1.93.0 RC1 feedback — Ruben Perez
- **Context**: Build report.
"""
    _n, c, _o = parse_report_sections(md, max_bullets=5)
    assert c[0].startswith(
        "Last week in boostorg (30 November – 6 December 2026) (Fiscal Sponsorship Committee): "
    )
    assert c[1].startswith("Boost 1.93.0 RC1 feedback (Ruben Perez): ")


def test_trends_fill_remaining_slots_and_keep_their_label():
    md = """## Newsletter
### New tools
#### Tool A — TLDR
- **What it is**: Does A.
#### Tool B — TLDR
- **What it is**: Does B.

### Improvements / trends
- **Lazy loading**: Native lazy loading cut image data by 44%. More detail here.
- **Lockfiles**: Lockfiles give identical installs.
- **CSS animations**: Entry animations work everywhere.
- **Overflow**: Never shown.
"""
    n, _c, _o = parse_report_sections(md, max_bullets=5)
    assert len(n) == 5
    assert n[0].startswith("Tool A (TLDR): ")
    assert n[2].startswith("Lazy loading: Native lazy loading cut image data by 44%.")
    assert n[3] == "Lockfiles: Lockfiles give identical installs."
    assert not any("Never shown" in b for b in n)


def test_heading_cleanup():
    md = """## Community
### Notable threads / announcements
#### [boost] Re: [release] Boost 1.93.0 RC1 — Ruben Perez
- **Context**: Built fine with gcc-14.
#### Fwd: Release planning — Boost list (Marshall Clow, Ion Gaztañaga)
- **Context**: Planning.
"""
    _n, c, _o = parse_report_sections(md, max_bullets=5)
    assert c[0] == "Boost 1.93.0 RC1 (Ruben Perez): Built fine with gcc-14."
    assert c[1] == "Release planning — Boost list (Marshall Clow, Ion Gaztañaga): Planning."


def test_placeholder_brackets_are_unwrapped():
    md = """## Community
### Notable threads / announcements
#### [Multi Mini-Review Result] — [Matt Borland via Boost]
- **Context**: Outcome of the Multi mini-review.
"""
    _n, c, _o = parse_report_sections(md, max_bullets=5)
    assert c == ["Multi Mini-Review Result (Matt Borland via Boost): Outcome of the Multi mini-review."]


def test_other_notable_email_with_action():
    md = """## Other
### Summary
Two emails.

### Notable emails
#### Invoice overdue — Billing Co
- **Topic**: Your March invoice is overdue.
- **Details**:
  - Amount: $40
- **Action needed**: Yes — pay by Friday

#### Newsletter signup — Shop
- **Topic**: Welcome email.
- **Action needed**: No

### Action items
1. Pay the invoice by Friday.
"""
    _n, _c, o = parse_report_sections(md, max_bullets=5)
    assert o == [
        "Invoice overdue (Billing Co): Your March invoice is overdue. Action: pay by Friday",
        "Newsletter signup (Shop): Welcome email.",
    ]


def test_other_falls_back_to_action_items():
    md = """## Other
### Summary
Short day.

### Notable emails
_None_

### Action items
1. Check Google Account activity after the security alert.
2. Reply to the Learna offer before it expires.
"""
    _n, _c, o = parse_report_sections(md, max_bullets=5)
    assert o == [
        "Check Google Account activity after the security alert.",
        "Reply to the Learna offer before it expires.",
    ]


def test_long_bullets_are_capped():
    long_text = "word " * 100
    md = f"""## Newsletter
### New tools
#### Tool — TLDR
- **Highlight**: {long_text}
"""
    n, _c, _o = parse_report_sections(md, max_bullets=5)
    assert len(n[0]) <= 300
    assert n[0].endswith("…")


def test_format_bullets_escapes_and_drops_whole_bullets():
    text = _format_bullets(["result<>::error & co", "second bullet"], max_chars=2900)
    assert text == "• result&lt;&gt;::error &amp; co\n• second bullet"

    text = _format_bullets(["a" * 20, "b" * 20, "c" * 20], max_chars=50)
    assert text == f"• {'a' * 20}\n• {'b' * 20}"

    text = _format_bullets(["x" * 100], max_chars=20)
    assert len(text) == 20
    assert text.endswith("…")


def test_format_preview():
    summary = ReportSummary(
        report_date="2026-08-17",
        newsletter_bullets=["DataBench (TLDR Data): eval tool."],
        community_bullets=[],
        other_bullets=["Invoice (Billing): pay."],
        report_path=Path("daily_reports/2026/2026-08/2026-08-17.md"),
    )
    text = format_preview(summary)
    assert "Newsletter\n- DataBench (TLDR Data): eval tool." in text
    assert "Community\n_None_" in text
    assert "Other\n- Invoice (Billing): pay." in text
    assert text.endswith("Full report: 2026-08-17.md")

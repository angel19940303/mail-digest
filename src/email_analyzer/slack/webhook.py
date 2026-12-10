"""Post report summaries to Slack via incoming webhook.

Turning the report Markdown into bullets lives in ``email_analyzer.slack.highlights``.
"""

from __future__ import annotations

import httpx

from email_analyzer.config import AppConfig
from email_analyzer.slack.base import ReportNotifier, ReportSummary


def _slack_escape(text: str) -> str:
    """Escape the three characters Slack mrkdwn treats as control characters."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _format_bullets(items: list[str], max_chars: int) -> str:
    """Render bullets, dropping whole bullets that would push the block past ``max_chars``."""
    if not items:
        return "_None_"
    lines: list[str] = []
    length = 0
    for item in items:
        line = f"• {_slack_escape(item)}"
        added = len(line) + (1 if lines else 0)
        if length + added > max_chars:
            if not lines:
                lines.append(line[: max_chars - 1] + "…")
            break
        lines.append(line)
        length += added
    return "\n".join(lines)


class WebhookNotifier:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.webhook_url = config.slack_webhook_url

    def send_daily(self, summary: ReportSummary) -> None:
        if not self.webhook_url:
            return
        max_chars = self.config.slack.max_chars_per_block
        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": f"Daily Email Report — {summary.report_date}",
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Newsletter*\n{_format_bullets(summary.newsletter_bullets, max_chars)}",
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Community*\n{_format_bullets(summary.community_bullets, max_chars)}",
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Other*\n{_format_bullets(summary.other_bullets, max_chars)}",
                },
            },
        ]
        if summary.report_path:
            blocks.append(
                {
                    "type": "context",
                    "elements": [
                        {
                            "type": "mrkdwn",
                            "text": f"Full report: `{summary.report_path.name}`",
                        }
                    ],
                }
            )
        payload = {"blocks": blocks}
        httpx.post(self.webhook_url, json=payload, timeout=30).raise_for_status()

    def send_error(self, message: str) -> None:
        if not self.webhook_url:
            return
        payload = {
            "blocks": [
                {
                    "type": "header",
                    "text": {"type": "plain_text", "text": "Mail Digest — Error"},
                },
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": message[: self.config.slack.max_chars_per_block]},
                },
            ]
        }
        httpx.post(self.webhook_url, json=payload, timeout=30).raise_for_status()


def get_notifier(config: AppConfig) -> ReportNotifier:
    return WebhookNotifier(config)

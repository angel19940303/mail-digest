import pytest

from email_analyzer.config import (
    AIConfig,
    AppConfig,
    GmailConfig,
    OpenRouterConfig,
    PathsConfig,
    ScheduleConfig,
    SenderRules,
    SlackConfig,
)
from email_analyzer.reports.ai_cli import claude_subprocess_env, prompt_file_for_mode

from email_analyzer.config import (
    AIConfig,
    AppConfig,
    GmailConfig,
    OpenRouterConfig,
    PathsConfig,
    ScheduleConfig,
    SenderRules,
    SlackConfig,
)
from email_analyzer.reports.ai_cli import (
    claude_command,
    claude_subprocess_env,
    prompt_file_for_mode,
)


def _config(openrouter: OpenRouterConfig, claude_model: str = "") -> AppConfig:
    return AppConfig(
        root=__import__("pathlib").Path("."),
        schedule=ScheduleConfig(),
        ai=AIConfig(openrouter=openrouter, claude_model=claude_model),
        gmail=GmailConfig(),
        paths=PathsConfig(),
        slack=SlackConfig(),
        sender_rules=SenderRules(),
    )


def test_openrouter_env(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-be-cleared")

    config = _config(
        OpenRouterConfig(
            enabled=True,
            api_key="sk-or-v1-test",
            default_sonnet_model="anthropic/claude-sonnet-4",
        )
    )
    env = claude_subprocess_env(config)

    assert env["ANTHROPIC_BASE_URL"] == "https://openrouter.ai/api"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "sk-or-v1-test"
    assert env["ANTHROPIC_API_KEY"] == ""
    assert env["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "anthropic/claude-sonnet-4"
    assert env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"


def test_openrouter_model_shorthand(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test")
    config = _config(
        OpenRouterConfig(
            enabled=True,
            api_key="sk-or-v1-test",
            model="openai/gpt-4o-mini",
        )
    )
    env = claude_subprocess_env(config)
    assert env["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "openai/gpt-4o-mini"
    assert env["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "openai/gpt-4o-mini"
    assert env["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "openai/gpt-4o-mini"


def test_normalize_output_handles_none():
    from email_analyzer.reports.ai_cli import _normalize_output

    assert _normalize_output(None) == ""
    assert _normalize_output("hello") == "hello"


def test_openrouter_disabled_passthrough(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "native-key")
    config = _config(OpenRouterConfig(enabled=False))
    env = claude_subprocess_env(config)
    assert env["ANTHROPIC_API_KEY"] == "native-key"


def test_claude_command_with_cli_login_uses_safe_mode_and_model(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    config = _config(OpenRouterConfig(enabled=False), claude_model="claude-sonnet-5-5")
    cmd = claude_command(config, claude_subprocess_env(config))
    assert "--safe-mode" in cmd
    assert "--bare" not in cmd
    assert cmd[cmd.index("--model") + 1] == "claude-sonnet-5-5"


def test_claude_command_with_api_key_uses_bare(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "native-key")
    config = _config(OpenRouterConfig(enabled=False))
    cmd = claude_command(config, claude_subprocess_env(config))
    assert "--bare" in cmd
    assert "--safe-mode" not in cmd
    assert "--model" not in cmd


def test_claude_command_openrouter_ignores_claude_model(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test")
    config = _config(
        OpenRouterConfig(
            enabled=True, api_key="sk-or-v1-test", model="anthropic/claude-sonnet-5.5"
        ),
        claude_model="claude-sonnet-5-5",
    )
    cmd = claude_command(config, claude_subprocess_env(config))
    assert "--bare" in cmd
    assert "--model" not in cmd


def test_prompt_file_for_mode_sections():
    config = _config(OpenRouterConfig(enabled=False))
    assert prompt_file_for_mode(config, "newsletter").name == "newsletter_section.md"
    assert prompt_file_for_mode(config, "community").name == "community_section.md"
    assert prompt_file_for_mode(config, "other").name == "other_section.md"
    assert prompt_file_for_mode(config, "weekly").name == "weekly_report.md"


def test_prompt_file_for_mode_unknown():
    config = _config(OpenRouterConfig(enabled=False))
    with pytest.raises(ValueError, match="Unknown prompt mode"):
        prompt_file_for_mode(config, "classify")

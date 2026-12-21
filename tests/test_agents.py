"""Keeps the reviewer subagents in .claude/agents loadable and referenced by CLAUDE.md."""

from pathlib import Path

ROOT = Path(__file__).parent.parent
AGENTS = ROOT / ".claude" / "agents"
EXPECTED = {"security-reviewer", "test-reviewer", "xtream-quirks-reviewer"}


def _frontmatter(path: Path) -> dict[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---", f"{path.name} must start with YAML frontmatter"
    end = lines.index("---", 1)
    fields = {}
    for line in lines[1:end]:
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def test_expected_agents_exist() -> None:
    assert {p.stem for p in AGENTS.glob("*.md")} >= EXPECTED


def test_agents_have_valid_frontmatter() -> None:
    for path in AGENTS.glob("*.md"):
        fields = _frontmatter(path)
        assert fields.get("name") == path.stem
        assert fields.get("description")
        tools = {t.strip() for t in fields.get("tools", "").split(",")}
        assert not tools & {"Write", "Edit", "NotebookEdit"}, f"{path.name} must be read-only"


def test_claude_md_mentions_every_agent() -> None:
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    for name in EXPECTED:
        assert name in text

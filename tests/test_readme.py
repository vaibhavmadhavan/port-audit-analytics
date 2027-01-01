"""The README is the first thing people try, so its commands, links and output must be right."""

import json
import re

import pytest

from auditpulse import cli
from auditpulse.config import PROJECT_ROOT

README = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
PAGES = [PROJECT_ROOT / "README.md", *sorted((PROJECT_ROOT / "docs").glob("*.md"))]


def anchors(page) -> set[str]:
    """Return the link names that GitHub gives to a page's headings."""
    headings = re.findall(r"^#+ (.+)$", page.read_text(encoding="utf-8"), re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", text.lower()).replace(" ", "-") for text in headings}


def test_every_command_exists(capsys):
    commands = set(re.findall(r"^auditpulse ([\w-]+)", README, re.MULTILINE))

    assert commands == {"demo", "ask", "download", "build", "run"}
    for command in commands:
        with pytest.raises(SystemExit) as exit_info:
            cli.main([command, "--help"])
        assert exit_info.value.code == 0
    capsys.readouterr()


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.name)
def test_every_link_to_a_file_works(page):
    for link in re.findall(r"\]\(([^)\s]+)\)", page.read_text(encoding="utf-8")):
        if link.startswith("https://"):
            continue
        name, _, anchor = link.partition("#")
        target = page.parent / name if name else page
        assert target.exists(), link
        assert not anchor or anchor in anchors(target), link


def test_the_example_output_is_real(practice, capsys):
    [example] = re.findall(r"```text\n(.+?)```", README, re.DOTALL)
    assert cli.main(["demo"]) == 0
    printed = capsys.readouterr().out.splitlines()

    assert len(example.splitlines()) > 5
    assert [line for line in example.splitlines() if line not in printed] == []


def test_claudes_score_is_the_published_one():
    port, practice = (
        json.loads((PROJECT_ROOT / "data" / "published" / f"{name}_answers.json").read_text())
        for name in ("port", "practice")
    )

    for kind, right in port["right"].items():
        assert f"| {kind} | {right} | {practice['right'][kind]} |\n" in README

"""Real port data must stay out of Git, because the repo is public."""

import shutil
import subprocess

import pytest

from auditpulse.config import PORT, PRACTICE, PROJECT_ROOT

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None or not (PROJECT_ROOT / ".git").exists(),
    reason="needs a Git checkout",
)


def is_ignored(path) -> bool:
    result = subprocess.run(
        ["git", "check-ignore", "--quiet", "--no-index", str(path)],
        cwd=PROJECT_ROOT,
        check=False,
    )
    assert result.returncode in (0, 1), "git check-ignore failed"
    return result.returncode == 0


@pytest.mark.parametrize(
    "path",
    [
        PORT.database,
        PORT.folder / "snapshot" / "payments.csv",
        PORT.folder / "memos" / "item.json",
        PORT.folder / "answers.json",
        PORT.folder / "trial.json",
        PROJECT_ROOT / "data" / "agreements" / "files" / "agreement.pdf",
        PROJECT_ROOT / "data" / "unexpected.csv",
        PRACTICE.database,
        PORT.item_list,
        PRACTICE.item_list,
        PROJECT_ROOT / ".env",
    ],
)
def test_private_files_are_ignored(path):
    assert is_ignored(path)


@pytest.mark.parametrize(
    "path",
    [
        PRACTICE.folder / "payments.csv",
        PROJECT_ROOT / "data" / "agreements" / "index.csv",
        PROJECT_ROOT / "data" / "published" / "port_answers.json",
    ],
)
def test_public_files_can_be_committed(path):
    assert not is_ignored(path)


def test_no_port_data_is_tracked():
    tracked = subprocess.run(
        ["git", "ls-files", "data/port", "data/agreements/files", "*.db"],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    assert tracked.stdout == ""

import pytest

from auditpulse import __version__
from auditpulse.cli import main


def test_version_is_printed(capsys):
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])

    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"auditpulse {__version__}"


def test_no_arguments_shows_help(capsys):
    assert main([]) == 0
    assert "usage: auditpulse" in capsys.readouterr().out

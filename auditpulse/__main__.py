"""Lets `python -m auditpulse` do the same as the `auditpulse` command."""

import sys

from auditpulse.cli import main

sys.exit(main())

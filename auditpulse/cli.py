"""The `auditpulse` command. Each build step adds its own subcommand here."""

import argparse
import sys
from collections.abc import Sequence
from decimal import Decimal

from auditpulse import __version__
from auditpulse.config import PORT
from auditpulse.source import checkbook_la


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="auditpulse", description="Review port payments.")
    parser.add_argument("--version", action="version", version=f"auditpulse {__version__}")
    commands = parser.add_subparsers(title="commands", metavar="COMMAND")

    download = commands.add_parser("download", help="fetch the port data and record a snapshot")
    download.add_argument(
        "--refresh",
        action="store_true",
        help="fetch a new snapshot and keep the current one under a dated name",
    )
    download.set_defaults(run=run_download)
    return parser


def run_download(args: argparse.Namespace) -> int:
    try:
        record = checkbook_la.download(PORT.folder, refresh=args.refresh)
    except checkbook_la.DownloadError as error:
        print(f"Download stopped: {error}", file=sys.stderr)
        return 1
    print(f"Saved {record['row_count']:,} lines worth ${Decimal(record['total']):,}.")
    print("Every fiscal year matches the source.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "run"):
        parser.print_help()
        return 0
    return args.run(args)

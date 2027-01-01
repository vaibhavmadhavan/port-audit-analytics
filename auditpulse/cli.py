"""The `auditpulse` command. Each build step adds its own subcommand here."""

import argparse
import sys
from collections.abc import Sequence
from contextlib import closing
from decimal import Decimal

from auditpulse import __version__
from auditpulse.audit_mcp.server import create_server
from auditpulse.build import build
from auditpulse.clean.payments import DataError
from auditpulse.config import DATASETS, PORT, PRACTICE, Dataset
from auditpulse.controls import runner
from auditpulse.evals.evaluate import evaluate
from auditpulse.evals.score import score
from auditpulse.evidence.lookups import latest_run
from auditpulse.llm import claude_code
from auditpulse.source import checkbook_la

SENT = "The records Claude looks up, including vendor names, will be sent to Anthropic."


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="auditpulse", description="Review port payments.")
    parser.add_argument("--version", action="version", version=f"auditpulse {__version__}")
    commands = parser.add_subparsers(title="commands", metavar="COMMAND")

    demo = commands.add_parser("demo", help="build, run and score the fictional practice set")
    demo.set_defaults(run=run_demo, dataset=PRACTICE.name)

    download = commands.add_parser("download", help="fetch the port data and record a snapshot")
    download.add_argument(
        "--refresh",
        action="store_true",
        help="fetch a new snapshot and keep the current one under a dated name",
    )
    download.set_defaults(run=run_download)

    build_command = commands.add_parser("build", help="clean the data and create the database")
    build_command.add_argument("--dataset", choices=DATASETS, default=PORT.name)
    build_command.set_defaults(run=run_build)

    controls = commands.add_parser("run", help="run the controls and list the items to review")
    controls.add_argument("--dataset", choices=DATASETS, default=PORT.name)
    controls.set_defaults(run=run_controls)

    score_command = commands.add_parser(
        "score", help="compare the latest practice run with the answer key"
    )
    score_command.set_defaults(run=run_score)

    ask = commands.add_parser("ask", help="ask Claude about the payments and the items")
    ask.add_argument("question", nargs="?", help="leave it out to open a conversation")
    ask.add_argument("--dataset", choices=DATASETS, default=PRACTICE.name)
    ask.set_defaults(run=run_ask)

    evaluate_command = commands.add_parser(
        "evaluate", help="ask Claude the questions with known answers and mark its replies"
    )
    evaluate_command.add_argument("--dataset", choices=DATASETS, default=PRACTICE.name)
    evaluate_command.add_argument(
        "--trial", action="store_true", help="use the 5 trial questions instead of the 15 scored"
    )
    evaluate_command.set_defaults(run=run_evaluation)

    serve = commands.add_parser("serve-mcp", help="offer the lookups to Claude over MCP")
    serve.add_argument("--dataset", choices=DATASETS, default=PRACTICE.name)
    serve.set_defaults(run=run_server)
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


def run_build(args: argparse.Namespace) -> int:
    dataset = DATASETS[args.dataset]
    print(f"Building the {dataset.name} database.")
    try:
        build(dataset)
    except DataError as error:
        print(f"Build stopped: {error}", file=sys.stderr)
        return 1
    print(f"Saved {dataset.database}")
    return 0


def run_controls(args: argparse.Namespace) -> int:
    dataset = DATASETS[args.dataset]
    print(f"Running the controls on the {dataset.name} data.")
    try:
        runner.run(dataset)
    except DataError as error:
        print(f"Run stopped: {error}", file=sys.stderr)
        return 1
    print(f"Saved the items to review in {dataset.item_list}")
    return 0


def run_score(args: argparse.Namespace) -> int:
    print("Scoring the latest practice run against the answer key.")
    try:
        perfect = score()
    except DataError as error:
        print(f"Scoring stopped: {error}", file=sys.stderr)
        return 1
    print("The score is perfect." if perfect else "The score isn't perfect.")
    return 0 if perfect else 1


def run_ask(args: argparse.Namespace) -> int:
    dataset = DATASETS[args.dataset]
    if dataset == PORT:
        print(SENT)
    else:
        print("This uses the fictional data. Add --dataset port to ask about the real payments.")
    try:
        check_for_items(dataset)
        if args.question is None:
            print("The first time, Claude Code asks whether you trust an empty folder. Choose Yes.")
            return claude_code.talk(dataset)
        print(f"\n{claude_code.ask(dataset, args.question).text}")
    except (DataError, claude_code.ClaudeError) as error:
        print(f"Couldn't ask Claude: {error}", file=sys.stderr)
        return 1
    return 0


def check_for_items(dataset: Dataset) -> None:
    """Stop before starting Claude if there is nothing to look up."""
    with closing(runner.open_database(dataset, read_only=True)) as connection:
        latest_run(connection)


def run_evaluation(args: argparse.Namespace) -> int:
    dataset = DATASETS[args.dataset]
    print(f"Scoring Claude's answers about the {dataset.name} data.")
    if dataset == PORT:
        print(SENT)
    try:
        check_for_items(dataset)
        evaluate(dataset, args.trial)
    except (DataError, claude_code.ClaudeError) as error:
        print(f"Scoring stopped: {error}", file=sys.stderr)
        return 1
    return 0


def run_server(args: argparse.Namespace) -> int:
    create_server(DATASETS[args.dataset]).run()
    return 0


def run_demo(args: argparse.Namespace) -> int:
    print("This demo uses fictional vendors and payments.")
    for step in (run_build, run_controls, run_score):
        print()
        if step(args):
            return 1
    print("\nOne item to review from each control")
    runner.print_examples(PRACTICE)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "run"):
        parser.print_help()
        return 0
    return args.run(args)

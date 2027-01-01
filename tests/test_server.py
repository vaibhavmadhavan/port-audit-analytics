"""The MCP server: only the five lookups, helpful errors, and no way to change a payment."""

import sys

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

from auditpulse import config
from auditpulse.audit_mcp.server import LOOKUPS, create_server
from auditpulse.controls import runner

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def dataset(practice):
    runner.run(practice, lambda text: None)
    return practice


async def call(client, name, **values):
    result = await client.call_tool(name, values)
    return result.is_error, "\n".join(block.text for block in result.content)


async def test_it_offers_only_the_five_lookups(dataset):
    async with Client(create_server(dataset), raise_exceptions=True) as client:
        tools = (await client.list_tools()).tools

    assert tuple(tool.name for tool in tools) == LOOKUPS
    for tool in tools:
        assert tool.annotations.read_only_hint
        assert tool.description
        assert "sql" not in str(tool.input_schema).lower()


async def test_every_lookup_answers_and_changes_nothing(dataset):
    before = dataset.database.read_bytes()
    async with Client(create_server(dataset), raise_exceptions=True) as client:
        answers = [
            await call(client, "list_items", control="CT001", vendor="tetherby", severity="HIGH"),
            await call(client, "get_item", item_id="CT001-0ab91da923"),
            await call(client, "get_vendor", vendor="tetherby"),
            await call(
                client,
                "find_payments",
                vendor="tetherby",
                paid_from="2024-09-02",
                paid_to="2024-11-05",
                min_amount=6945,
                max_amount=6945,
                description="bilge pump",
            ),
            await call(client, "get_invoice", invoice="17680", vendor="tetherby"),
        ]

    assert [is_error for is_error, _ in answers] == [False, False, False, False, True]
    assert all("Tetherby Pump & Valve" in text for _, text in answers)
    assert "Net $13,890.00 in 2 invoice payments" in answers[3][1]
    assert "2 invoices match '17680'. Use one of these IDs" in answers[4][1]
    assert dataset.database.read_bytes() == before


async def test_mistakes_come_back_as_errors_that_say_what_to_do(dataset):
    async with Client(create_server(dataset)) as client:
        wrong_id = await call(client, "get_item", item_id="CT001-123")
        wrong_day = await call(client, "find_payments", vendor="tetherby", paid_from="May 2024")
        wrong_control = await call(client, "list_items", control="CT006")

    assert wrong_id[0] and "Use list_items to see them" in wrong_id[1]
    assert wrong_day[0] and "Write it as YYYY-MM-DD" in wrong_day[1]
    assert wrong_control[0]


async def test_a_missing_database_says_which_command_to_run(practice):
    practice.database.unlink()
    async with Client(create_server(practice)) as client:
        is_error, text = await call(client, "list_items")

    assert is_error and "Run `auditpulse build --dataset practice` first" in text


@pytest.mark.parametrize(("name", "about"), [("practice", "fictional"), ("port", "real")])
async def test_claude_is_told_which_data_it_has(name, about):
    instructions = create_server(config.DATASETS[name]).instructions

    assert f"data is {about}." in instructions
    assert "never say or hint that a vendor or person did something wrong" in instructions
    assert "It doesn't hold approvals, contracts" in instructions
    assert len(instructions) < 2_000  # Claude Code cuts longer instructions


async def test_it_starts_the_way_claude_code_starts_it(dataset):
    code = (
        "import pathlib, sys, auditpulse.config as config;"
        "config.DATA_DIR = pathlib.Path(sys.argv.pop(1));"
        "from auditpulse.cli import main; sys.exit(main())"
    )
    folder = str(config.DATA_DIR)
    command = ["-c", code, folder, "serve-mcp", "--dataset", "practice"]
    server = stdio_client(StdioServerParameters(command=sys.executable, args=command))
    async with Client(server) as client:
        names = tuple(tool.name for tool in (await client.list_tools()).tools)
        is_error, text = await call(client, "get_vendor", vendor="tetherby")

    assert names == LOOKUPS
    assert not is_error and text.startswith("vendor:port:15760 Tetherby Pump & Valve")

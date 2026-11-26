import asyncio
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

async def check(host, expected, calls):
    async with streamablehttp_client(f"http://{host}:8000/mcp") as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.list_tools()
            names = {tool.name for tool in result.tools}
            assert names == expected, f"Неожиданный набор инструментов: {names}"
            print(f"\n{host}: {', '.join(sorted(names))}", flush=True)

            for name, arguments in calls:
                response = await session.call_tool(name, arguments)
                assert not response.isError, f"Ошибка инструмента {name}: {response}"
                print(f"\n{name}:", flush=True)
                for block in response.content:
                    if hasattr(block, "text"):
                        print(block.text, flush=True)

async def main():
    await check(
        "mcp-tickets",
        {"get_ticket", "update_ticket", "save_report"},
        [("get_ticket", {"ticket_id": "T-1001"})],
    )
    await check(
        "mcp-knowledge",
        {"get_service", "get_runbook"},
        [
            ("get_service", {"service_id": "portal"}),
            ("get_runbook", {"service_id": "portal"}),
        ],
    )
    print("\nOK: оба MCP-сервера отвечают, доступны 5 инструментов.")

async def run():
    await asyncio.wait_for(main(), timeout=45)

asyncio.run(run())

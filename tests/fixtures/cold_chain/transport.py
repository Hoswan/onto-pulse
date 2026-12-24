import asyncio
import json

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from pipeline import base, os, save, url, ws


async def test(client_http):
    results = {}
    stdio = StdioServerParameters(
        command="ontopulse-mcp",
        args=[],
        env={
            k: v
            for k, v in os.environ.items()
            if k.startswith("ONTOPULSE_DATABASE_")
            or k
            in (
                "PATH",
                "HOME",
                "ONTOPULSE_ENV",
                "ONTOPULSE_GRANT_KEY",
                "ONTOPULSE_WORKSPACE",
                "ONTOPULSE_ADMIN_TOKEN",
            )
        },
    )
    for label, cm in [
        ("stdio", stdio_client(stdio)),
        (
            "scoped",
            streamable_http_client(url + "/api/v1" + base + "/mcp", http_client=client_http),
        ),
    ]:
        data = {}
        results[label] = data
        try:
            async with asyncio.timeout(15), cm as pipes, ClientSession(*pipes[:2]) as client:
                init = await client.initialize()
                data["version"] = init.protocol_version
                data["tools"] = [t.name for t in (await client.list_tools()).tools]
                if label == "stdio":
                    x = await client.call_tool(
                        "onto_retrieve", {"namespace_slug": ws, "question": "有效签收货值"}
                    )
                else:
                    x = await client.call_tool("onto_query_object", {"class_name": "Recall"})
                    assert json.loads(x.content[0].text)["rows"] == [{"lot": "A"}, {"lot": "B"}]
                data["error"] = x.is_error
                data["answer"] = x.content[0].text[:240]
        except Exception as exc:
            import traceback

            traceback.print_exc()
            while isinstance(exc, BaseExceptionGroup):
                exc = exc.exceptions[0]
            data["error"] = str(exc)[:220]
        assert data["error"] is False and {
            "onto_resolve",
            "onto_schema_discover",
            "onto_query_object",
            "onto_schema_show",
        } <= set(data["tools"]), data
        if label == "stdio":
            assert "onto_catalog" in data["tools"]
        else:
            assert "onto_exec_action" not in data["tools"]
        print(label, data)
        save("transports", results)


async def main():
    async with create_mcp_http_client(
        headers={"X-Grant-Key": os.environ["ONTOPULSE_GRANT_KEY"]}
    ) as http_client:
        await test(http_client)


asyncio.run(main())

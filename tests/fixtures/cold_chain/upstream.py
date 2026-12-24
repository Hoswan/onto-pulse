"""Compare the ontology platform connector and the SDK client against the very same SDK server."""

import asyncio
import importlib.metadata
import socket
import threading
import time

import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server import MCPServer
from pipeline import api, save


async def sdk(url):
    async with streamable_http_client(url) as pipes, ClientSession(*pipes[:2]) as session:
        await session.initialize()
        names = [x.name for x in (await session.list_tools()).tools]
        reply = await session.call_tool("get_waivers", {})
        return dict(tools=names, success=not reply.is_error, answer=reply.content[0].text)


def run():
    results = {"version": importlib.metadata.version("mcp")}
    for mode in [False, True]:
        svc = MCPServer("waivers")

        @svc.tool()
        def get_waivers() -> dict[str, list[int]]:
            return {"waived_ids": [103]}

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            url = "http://127.0.0.1:" + str(sock.getsockname()[1]) + "/mcp"
            server = uvicorn.Server(
                uvicorn.Config(
                    svc.streamable_http_app(stateless_http=mode, json_response=mode),
                    log_level="warning",
                )
            )
            th = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            th.start()
            try:
                for _ in range(150):
                    if server.started:
                        break
                    time.sleep(0.02)
                ref = asyncio.run(sdk(url))
                conn = api(
                    "/sources/test-config", dict(kind="mcp_server", config={"endpoint_url": url})
                )
                from ontopulse.connectors.mcp_source import McpSourceConnector

                response = McpSourceConnector({"endpoint_url": url, "transport": "sdk"}).probe(
                    "call_tool", {"tool_name": "get_waivers"}
                )
                assert conn["ok"] and response.ok and response.data == {"waived_ids": [103]}, (
                    conn,
                    response,
                )
                results["stateless_json" if mode else "standard"] = {
                    "sdk": ref,
                    "platform": conn,
                    "answer": response.data,
                }
            finally:
                server.should_exit = True
                th.join(3)
    print(save("upstream", results))


if __name__ == "__main__":
    run()

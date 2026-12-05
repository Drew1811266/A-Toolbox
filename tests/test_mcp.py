"""Use a real stdio pipe and the public MCP client, including serialized fallback content."""

import asyncio
import json
import os
import sys
from datetime import timedelta

from conftest import ROOT, require
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image


def test_project_stdio_discovery_and_export(service):
    require(service, "image_resize")

    async def exercise():
        args = ["-m", "a_toolbox", "serve", "--workspace", str(service.workspace.root)]
        params = StdioServerParameters(
            command=sys.executable, args=args, cwd=str(ROOT), env=dict(os.environ)
        )
        async with (
            stdio_client(params) as (rx, tx),
            ClientSession(
                rx, tx, read_timeout_seconds=timedelta(seconds=110)
            ) as client,
        ):
            await client.initialize()
            names = {t.name for t in (await client.list_tools()).tools}
            status = await client.call_tool("toolbox_status", {})
            assert names == {"toolbox_status"} | {
                r["id"]
                for r in status.structuredContent["tasks"]
                if r["state"] == "Ready"
            }
            answer = await client.call_tool(
                "image_resize", {"path": "portrait.jpg", "max_edge_px": 1600}
            )
            assert not answer.isError and answer.structuredContent == json.loads(
                answer.content[0].text
            )
            with Image.open(
                service.workspace.root / answer.structuredContent["output"]["path"]
            ) as image:
                assert image.size == (1200, 1600)
            error = await client.call_tool(
                "image_resize", {"path": "portrait.jpg", "max_edge_px": 0}
            )
            assert (
                error.isError
                and error.structuredContent["error"]["code"] == "invalid_arguments"
            )

    asyncio.run(exercise())

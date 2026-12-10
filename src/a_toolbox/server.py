"""The local MCP transport only translates declarations, responses and errors."""

import json
from importlib.metadata import version

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from .contracts import ToolError

STATUS_SCHEMA = {
    "type": "object",
    "required": ["tasks", "engines", "issues"],
    "properties": {
        "tasks": {"type": "array", "items": {"type": "object"}},
        "engines": {"type": "object"},
        "issues": {"type": "array", "items": {"type": "object"}},
    },
}


def create_server(runtime):
    server = Server(
        "A-Toolbox",
        version=version("a-toolbox"),
        instructions="Use workspace-relative paths for files and folders. Use asset_inspect for file-specific task suggestions, document_extract for page citations, and asset_search to find passages or frames. The optional video_download tool takes one public video URL. See toolbox_status for availability and setup hints. Each export returns output.path for the next tool.",
    )

    @server.list_tools()
    async def list_tools():
        listing = [
            types.Tool(
                name="toolbox_status",
                title="Toolbox status",
                description="List supported tasks, readiness and setup hints.",
                inputSchema={
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                outputSchema=STATUS_SCHEMA,
            )
        ]
        for row in runtime.registry.ready.values():
            t = row.task
            listing.append(
                types.Tool(
                    name=t.name,
                    title=t.title,
                    description=f"{t.description} Input: {t.input_label}. Output: {t.output_label}.",
                    inputSchema=row.input_schema,
                    outputSchema=t.output_schema,
                )
            )
        return listing

    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        try:
            return await runtime.call(name, arguments)
        except ToolError as exc:
            error = {"error": exc.as_dict()}
            return types.CallToolResult(
                isError=True,
                structuredContent=error,
                content=[
                    types.TextContent(
                        type="text", text=json.dumps(error, ensure_ascii=False)
                    )
                ],
            )

    return server


async def serve(runtime):
    server = create_server(runtime)
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())

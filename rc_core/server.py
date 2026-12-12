"""MCP adapter. Run synchronous browser work off the event loop."""

import asyncio

from mcp.server.fastmcp import FastMCP

from .evidence import (
    capture_screenshot,
    collect_console_errors,
    compare_runs,
    generate_report,
    get_verification_status,
    list_runs,
)
from .models import verify_requirements
from .runner import check_responsive, dependency_status, measure_performance, verify


def create_server():
    import functools

    server = FastMCP("realitycheck")

    def register(fn):
        @functools.wraps(fn)
        async def run(*args, **kwargs):
            return await asyncio.to_thread(fn, *args, **kwargs)

        server.tool()(run)

    for fn in (
        verify,
        verify_requirements,
        check_responsive,
        measure_performance,
        dependency_status,
        list_runs,
        capture_screenshot,
        compare_runs,
        collect_console_errors,
        generate_report,
        get_verification_status,
    ):
        register(fn)
    return server

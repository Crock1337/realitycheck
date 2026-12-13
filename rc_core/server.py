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
from .guard import analyze_prompt
from .models import verify_requirements
from .runner import check_responsive, dependency_status, measure_performance, verify
from .tasks import audit_task, begin_prompt, begin_task, task_status, verify_task


def create_server():
    import functools

    server = FastMCP("realitycheck")

    def register(fn):
        @functools.wraps(fn)
        async def run(*args, **kwargs):
            return await asyncio.to_thread(fn, *args, **kwargs)

        server.tool()(run)

    for fn in (
        audit_task,
        task_status,
        analyze_prompt,
        begin_prompt,
        begin_task,
        verify_task,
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

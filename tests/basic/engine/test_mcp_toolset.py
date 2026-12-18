import pytest

from marvin import Agent
from marvin._internal.integrations.mcp import MCPManager


async def test_fastmcp_tool_calls_and_cleanup():
    from fastmcp import FastMCP
    from fastmcp.exceptions import ToolError

    server = FastMCP("compatibility")

    @server.tool
    async def divide(a: int, b: int) -> float:
        return a / b

    agent = Agent(mcp_servers=[server])
    toolset = agent.get_mcp_servers()[0]
    manager = MCPManager()
    try:
        assert await manager.start_servers(agent) == [toolset]
        result = await toolset.client.call_tool("divide", {"a": 84, "b": 2})
        assert result.data == 42
        with pytest.raises(ToolError):
            await toolset.client.call_tool("divide", {"a": 84, "b": 0})
        assert await manager.start_servers(agent) == [toolset]
        assert len(manager.active_servers) == 1
        assert agent.get_mcp_servers()[0] is toolset
        result = await toolset.client.call_tool("divide", {"a": 30, "b": 2})
        assert result.data == 15
    finally:
        await manager.cleanup()
    assert not toolset.client.is_connected()


async def test_reused_manager_scopes_toolsets_to_each_agent() -> None:
    from fastmcp import FastMCP

    writer = Agent(mcp_servers=[FastMCP("writing")])
    reviewer = Agent(mcp_servers=[FastMCP("review")])
    writing = writer.get_mcp_servers()[0]
    review = reviewer.get_mcp_servers()[0]
    both = Agent(mcp_servers=[review, writing, review])
    manager = MCPManager()
    try:
        writer_servers = await manager.start_servers(writer)
        assert await manager.start_servers(reviewer) == [review]
        assert writer_servers == [writing]
        assert await manager.start_servers(both) == [review, writing]
        assert await manager.start_servers(Agent()) == []
        assert await manager.start_servers(writer) == [writing]
        assert writing.client.is_connected() and review.client.is_connected()
    finally:
        await manager.cleanup()
    assert not writing.client.is_connected()
    assert not review.client.is_connected()

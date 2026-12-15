"""OpsPilot MCP server.

Exposes the existing read-only connectors (Prometheus, Loki, ShopPulse,
GitHub) as MCP tools for consumption by future AI agents (e.g. LangGraph).

Transport: Streamable HTTP, mounted into the FastAPI app at /mcp.
Tools are registered by importing the modules in src/mcp_server/tools/.
"""

from mcp.server.mcpserver import MCPServer

mcp = MCPServer(
    name="opspilot",
    title="OpsPilot Observability",
    description=(
        "Read-only observability tools for the ShopPulse demo stack: "
        "Prometheus metrics, Loki logs, ShopPulse health/build/fault metadata, "
        "and GitHub commit history. No write or remediation capabilities."
    ),
    version="0.1.0",
)

# Import tool modules for registration side-effects.
from src.mcp_server.tools import (  # noqa: E402,F401
    app_tools,
    github_tools,
    loki_tools,
    prometheus_tools,
    shoppulse_tools,
)

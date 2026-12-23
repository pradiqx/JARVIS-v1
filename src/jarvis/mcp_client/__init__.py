"""Dynamic MCP (stdio and streamable-http) client configuration, adapter, and manager."""

from jarvis.mcp_client.adapter import (
    MCPToolAdapter,
    MCPToolDescriptor,
    make_mcp_tool_name,
    normalize_mcp_call_result,
)
from jarvis.mcp_client.client_manager import (
    MCPClientManager,
    MCPServerRecord,
    MCPStatus,
)
from jarvis.mcp_client.config import (
    MCPConfigStore,
    MCPServerConfig,
    MCPServersFile,
    build_safe_stdio_env,
    expand_env_placeholders,
    expand_http_headers,
    redact_endpoint_summary,
)

__all__ = [
    "MCPClientManager",
    "MCPConfigStore",
    "MCPServerConfig",
    "MCPServerRecord",
    "MCPServersFile",
    "MCPStatus",
    "MCPToolAdapter",
    "MCPToolDescriptor",
    "build_safe_stdio_env",
    "expand_env_placeholders",
    "expand_http_headers",
    "make_mcp_tool_name",
    "normalize_mcp_call_result",
    "redact_endpoint_summary",
]

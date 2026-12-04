"""maza-mcp - a Model Context Protocol (MCP) server for MazaCoin (MAZA).

Standard library only. Money is integer satoshis everywhere it is handled;
decimal strings cross the wire. See docs/DESIGN.md for the architecture and
the safety model, docs/BENEFITS.md for what the server is good for.
"""

__version__ = "0.1.1"
SERVER_NAME = "maza-mcp"
USER_AGENT = "maza-mcp/" + __version__ + " (Model Context Protocol server for MazaCoin)"

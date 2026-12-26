"""Start the installed MCP server over stdio and check that it lists the expected tools.

Usage: python mcp_smoke.py /path/to/schema-extractor-mcp
No model is called: only `initialize` and `tools/list` are sent.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

EXPECTED = {"extract_structured", "extract_custom", "extract_news_with_selectors", "list_schemas"}


def main(command: str) -> int:
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                    "clientInfo": {"name": "ci-smoke", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ]
    env = {**os.environ, "MODEL_BACKEND": "ollama", "PYDANTIC_AI_NO_BANNER": "1"}
    with subprocess.Popen([command], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, env=env) as server:
        assert server.stdin and server.stdout
        replies: dict[int, dict] = {}
        for message in messages:
            server.stdin.write(json.dumps(message) + "\n")
            server.stdin.flush()
            if "id" in message:
                line = server.stdout.readline()
                if not line:
                    print("server exited:", server.stderr.read() if server.stderr else "")
                    return 1
                replies[message["id"]] = json.loads(line)
        server.terminate()
    tools = {tool["name"] for tool in replies[2]["result"]["tools"]}
    print("server:", replies[1]["result"]["serverInfo"]["name"], "| tools:", sorted(tools))
    if missing := EXPECTED - tools:
        print("missing tools:", sorted(missing))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))

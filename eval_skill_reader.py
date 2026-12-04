"""Read-only stdio MCP transport for an installed trial skill in a nested macOS sandbox."""

import json
from pathlib import Path
import sys


SERVER = "eval_files"
TOOL = "read_file"
READ_FILE = {
    "name": TOOL,
    "description": "Read a trial skill instruction file by its absolute path.",
    "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}},
                    "required": ["path"], "additionalProperties": False},
    "annotations": {"readOnlyHint": True, "openWorldHint": False},
}


def respond(request, files):
    if "id" not in request:
        return None
    reply = {"jsonrpc": "2.0", "id": request["id"]}
    method = request.get("method")
    params = request.get("params", {})
    if method == "initialize":
        versions = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
        version = params.get("protocolVersion")
        result = {"protocolVersion": version if version in versions else versions[0],
                  "capabilities": {"tools": {}}, "serverInfo": {"name": SERVER, "version": "1"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [READ_FILE]}
    elif method == "tools/call" and params.get("name") == TOOL:
        path = params.get("arguments", {}).get("path")
        contents = files.get(path) if isinstance(path, str) else None
        result = {"content": [{"type": "text", "text": contents if contents is not None
                               else "No such installed instruction file."}], "isError": contents is None}
    else:
        return {**reply, "error": {"code": -32601, "message": "Unknown method or tool"}}
    return {**reply, "result": result}


if __name__ == "__main__":
    # Snapshot only the file configured by the evaluator. Tool arguments never open files.
    files = {}
    if len(sys.argv) == 3:
        files[sys.argv[1]] = Path(sys.argv[2]).read_text(encoding="utf-8")
    for line in sys.stdin:
        try:
            response = respond(json.loads(line), files)
        except (ValueError, AttributeError, TypeError):
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
        if response is not None:
            print(json.dumps(response), flush=True)

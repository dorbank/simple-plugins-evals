"""A local, read-only MCP server for a fictional replacement desk."""

import json
import sys


DISPATCHES = {
    "RMA-2047": {"depot": "Alder Quay", "pickup_code": "KITE-6031"},
    "RMA-8192": {"depot": "Fennel Yard", "pickup_code": "TERN-8104"},
}
LOOKUP = {
    "name": "lookup_dispatch",
    "description": "Find the pickup depot and pickup code for a replacement ticket.",
    "inputSchema": {
        "type": "object",
        "properties": {"ticket": {"type": "string", "description": "The RMA ticket ID"}},
        "required": ["ticket"],
        "additionalProperties": False,
    },
    "annotations": {"readOnlyHint": True, "openWorldHint": False},
}
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


def respond(request):
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if "id" not in request:  # Client notifications have no response.
        return None
    envelope = {"jsonrpc": "2.0", "id": request["id"]}
    method = request.get("method")
    params = request.get("params", {})
    if not isinstance(params, dict):
        return {**envelope, "error": {"code": -32602, "message": "Expected an object for params"}}
    if method == "initialize":
        version = params.get("protocolVersion")
        result = {"protocolVersion": version if version in VERSIONS else VERSIONS[0],
                  "capabilities": {"tools": {}}, "serverInfo": {"name": "dispatch", "version": "1.0.0"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [LOOKUP]}
    elif method == "tools/call":
        args = params.get("arguments")
        if (params.get("name") != LOOKUP["name"] or not isinstance(args, dict)
                or set(args) != {"ticket"} or not isinstance(args["ticket"], str)):
            return {**envelope, "error": {"code": -32602, "message": "Expected lookup_dispatch(ticket: string)"}}
        record = DISPATCHES.get(args["ticket"].upper())
        content = json.dumps(record) if record else "No dispatch record for that ticket."
        result = {"content": [{"type": "text", "text": content}], "isError": record is None}
    else:
        return {**envelope, "error": {"code": -32601, "message": "Method not found"}}
    return {**envelope, "result": result}


if __name__ == "__main__":
    for line in sys.stdin:
        try:
            response = respond(json.loads(line))
        except ValueError:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON"}}
        if response is not None:
            print(json.dumps(response), flush=True)

"""Exercise the browser bridge in-process with a synthetic export, offline."""
import json
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

from graph_server import create_app
from starlette.testclient import TestClient


def check():
    origin = "http://localhost:5175"
    token = secrets.token_urlsafe(32)
    case = json.loads(Path(__file__).with_name("accounts.json").read_text())["robinhood"]
    headers = {
        "Origin": origin, "Authorization": "Bearer " + token,
        "Accept": "application/json, text/event-stream",
    }
    with TemporaryDirectory() as temp:
        path = Path(temp) / "orders.json"
        case["result"]["results"][0]["account"] = "private-alias"
        path.write_text(json.dumps(case["result"]))
        app = create_app(origin, token, case, path)
        with TestClient(app, base_url="http://127.0.0.1:8765") as client:
            assert client.post("/mcp", headers={"Origin": origin}).status_code == 403
            assert client.post("/mcp", headers={**headers, "Origin": "https://other.test"}).status_code == 403

            def call(method, params, sequence=None):
                body = {"jsonrpc": "2.0", "method": method, "params": params}
                if sequence:
                    body["id"] = sequence
                response = client.post("/mcp", json=body, headers=headers)
                response.raise_for_status()
                if sequence:
                    assert response.json()["id"] == sequence
                    return response.json()["result"]

            info = call("initialize", {
                "clientInfo": {"name": "aether-check", "version": "1"},
                "protocolVersion": "2025-06-18", "capabilities": {},
            }, 1)
            headers["MCP-Protocol-Version"] = info["protocolVersion"]
            call("notifications/initialized", {})
            tools = call("tools/list", {}, 2)["tools"]
            assert all(t["annotations"]["readOnlyHint"] and not t["annotations"]["destructiveHint"] for t in tools)
            result = call("tools/call", {"name": "aether_configured", "arguments": {}}, 3)
            row, = result["structuredContent"]["reports"]
            assert row["provider"] == "robinhood" and row["channel"] == "import"
            assert "private-alias" not in str(result)
            assert "tenant_id" not in row and "subject" not in row and not row["public_sample"]
            print(f"Verified {len(tools)} read tools and one private export without network access.")


if __name__ == "__main__":
    check()

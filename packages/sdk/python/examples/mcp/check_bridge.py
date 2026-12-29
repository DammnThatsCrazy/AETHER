"""Exercise all private account mappings through the loopback bridge, offline."""
import json
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

from graph_server import create_app
from starlette.testclient import TestClient


def check():
    origin = "http://localhost:5175"
    token = secrets.token_urlsafe(32)
    accounts = json.loads(Path(__file__).with_name("accounts.json").read_text())
    case = accounts["robinhood"]
    headers = {
        "Origin": origin, "Authorization": "Bearer " + token,
        "Accept": "application/json, text/event-stream",
    }
    with TemporaryDirectory() as temp:
        path = Path(temp) / "orders.json"
        case["result"]["results"][0]["account"] = "private-alias"
        path.write_text(json.dumps(case["result"]))
        plan = Path(temp) / "accounts.plan.json"
        entries = {}
        for name, account in accounts.items():
            export = Path(temp) / f"{name}.json"
            export.write_text(json.dumps(account["result"]))
            entries[name] = {"reader": "export", "file": export.name, "feed": account["feed"]}
        plan.write_text(json.dumps(entries))
        app = create_app(origin, token, case, path, plan)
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
            for seq, (name, account) in enumerate(accounts.items(), start=4):
                result = call("tools/call", {"name": f"aether_plan_{name}", "arguments": {}}, seq)
                entry, = result["structuredContent"]["reports"]
                assert entry["provider"] == account["feed"]["provider"]
                assert entry["channel"] == "import" and not entry["public_sample"]
                assert {"subject", "participants", "tenant_id"}.isdisjoint(entry)
                assert "private-alias" not in str(result)
            print(f"Verified {len(tools)} read tools including {len(accounts)} account mappings offline.")


if __name__ == "__main__":
    check()

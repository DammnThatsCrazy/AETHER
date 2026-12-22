"""A deeply nested body is refused by the assembled app like any other bad JSON."""

import os
import subprocess
import sys
from pathlib import Path

API = Path(__file__).resolve().parents[2]

SCRIPT = """
import sys
sys.path[:0] = [sys.argv[1], sys.argv[2]]
import main
from fastapi.testclient import TestClient
client = TestClient(main.app, raise_server_exceptions=False)
body = "[" * 90_000
reply = client.post("/v1/kyber/auth/bootstrap", content=body, headers={"Content-Type": "application/json"})
print("STATUS", reply.status_code)
"""


def test_a_deeply_nested_body_is_a_client_error():
    # A separate process, because what this guards against would end this one.
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(API), str(API.parents[1])],
        capture_output=True, text=True, timeout=120, env={**os.environ, "AETHER_ENV": "local"},
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert "STATUS 4" in done.stdout

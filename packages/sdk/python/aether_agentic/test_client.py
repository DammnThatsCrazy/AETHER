"""Wire-level tests against an isolated loopback intake."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from aether_agentic import IngestionClient, IngestionError, build_agent_event


@pytest.fixture
def intake():
    requests = []
    answers = []
    sent = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers, data))
            if answers:
                status, reply = answers.pop(0)
            elif self.path == "/v1/consent/records":
                status, reply = 200, {"data": {"authoritative_receipt_ids": ["receipt"]}}
            else:
                status, reply = 200, {"accepted": len(data["batch"]), "duplicates": 0, "rejected": 0}
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())
            sent.set()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{server.server_port}", requests, answers, sent
        server.shutdown()
        thread.join()


def test_choice_then_batch_and_retry(intake):
    url, requests, answers, _ = intake
    with IngestionClient(url, "pk_client", anonymous_id="anon", site_id="site",
                         session_id="sess", batch_size=2, flush_interval=0) as client:
        assert client.observe("seat_assigned") is None
        client.grant(["analytics", "commerce"])
        assert client.last_health.dropped_by_consent == 1
        assert client.observe("seat_assigned", context={"consent": {"analytics": True}}) is None
        client.observe("seat_assigned", event_id="event-1")
        answers.extend([(503, {}), (200, {"accepted": 1, "duplicates": 1, "rejected": 0})])
        client.track("checkout")
        assert client.last_health.duplicate == client.last_health.accepted == 1
        assert client.last_health.dropped_by_consent == 1
    assert [r[0] for r in requests] == ["/v1/consent/records", "/v1/batch", "/v1/batch"]
    assert requests[0][2]["anonymous_id"] == "anon"
    assert "subject_id" not in requests[0][2]
    for _, headers, _ in requests:
        assert headers["Authorization"] == "Bearer pk_client"
        assert headers["X-Aether-Site"] == "site"
    assert requests[1][2] == requests[2][2]
    batch = requests[-1][2]["batch"]
    assert batch[0]["id"] == "event-1"
    assert batch[1]["context"]["sequence"] == {"event": 1}
    assert batch[1]["properties"]["event"] == "checkout"
    assert batch[1]["context"]["surface"] == "server"


def test_receipt_failure_blocks_batch_and_retry_is_stable(intake):
    url, requests, answers, _ = intake
    client = IngestionClient(url, "secret", anonymous_id="a", retries=0, flush_interval=0)
    answers.append((503, {}))
    with pytest.raises(IngestionError):
        client.grant(["analytics"])
    client.track("before withdrawal")
    client.revoke(["analytics"])
    assert client.last_health.dropped_by_consent == 1
    assert requests[0][2] == requests[1][2]
    assert requests[2][2]["granted"] is False
    assert all(path == "/v1/consent/records" for path, _, _ in requests)
    assert client.track("after withdrawal") is None
    client.close()


def test_ambiguous_ack_and_rejection(intake):
    url, requests, answers, _ = intake
    client = IngestionClient(url, "secret", anonymous_id="a", consent={"agent": True}, flush_interval=0)
    event = build_agent_event(tenant_id="never-forward", event_name="agent_task_started",
                              source={}, actor={}, object={}, action={})
    client.observe(event)
    answers.extend([(200, {}), (200, {"rejected": 1, "events": [{"reason": "consent_required"}]})])
    with pytest.raises(IngestionError):
        client.flush()
    assert client.last_health.queue_depth == 1
    assert client.flush().rejected == 1
    assert client.last_response["events"][0]["reason"] == "consent_required"
    assert "never-forward" not in str(requests)
    assert requests[0][2]["batch"] == requests[1][2]["batch"]
    with pytest.raises(ValueError):
        client.observe("unknown")
    client.close()


def test_periodic_delivery_and_shutdown(intake):
    url, requests, _, sent = intake
    client = IngestionClient(url, "secret", anonymous_id="a", consent={"analytics": True}, flush_interval=.02)
    client.track("test")
    assert sent.wait(3)
    client.close()
    assert len(requests) == 1
    with pytest.raises(RuntimeError):
        client.track("late")


def test_refuses_insecure_endpoints_and_missing_site():
    with pytest.raises(ValueError):
        IngestionClient("http://nonlocal.example", "secret", anonymous_id="a")
    with pytest.raises(ValueError):
        IngestionClient("https://api.example", "pk_demo", anonymous_id="a")


def test_prebuilt_behavior_event_keeps_occurrence_and_device(intake):
    from aether_agentic import build_behavior_event

    url, requests, _, _ = intake
    event = build_behavior_event(
        event_type="agent_action_selected", agent_id="agent", message_id="message",
        timestamp="2026-01-01T10:00:00Z", session_id="session", anonymous_id="device",
        deployment={"deploymentId": "demo"},
    )
    with IngestionClient(url, "secret", anonymous_id="device", session_id="session",
                         consent={"agent": True}, flush_interval=0) as client:
        assert client.enqueue(event) == "message"
        with pytest.raises(ValueError):
            client.enqueue({**event, "anonymousId": "other"})
        with pytest.raises(ValueError):
            client.enqueue({**event, "properties": {"prompt": "private"}})
    sent = requests[0][2]["batch"][0]
    assert sent["timestamp"] == event["timestamp"]
    assert sent["context"]["agentDeployment"] == event["context"]["agentDeployment"]


def test_missing_receipt_ids_cannot_unblock_events(intake):
    url, requests, answers, _ = intake
    with IngestionClient(url, "secret", anonymous_id="device", flush_interval=0) as client:
        answers.append((200, {"data": {"authoritative_receipt_ids": "invalid"}}))
        with pytest.raises(IngestionError):
            client.grant(["analytics"])
        client.track("event")
    assert requests[0][2] == requests[1][2]
    assert requests[2][0] == "/v1/batch"


def test_invalid_context_cannot_block_later_delivery(intake):
    url, requests, _, _ = intake
    with IngestionClient(url, "secret", anonymous_id="device", consent={"analytics": True},
                         flush_interval=0) as client:
        for context in ({"custom": 1}, {"journey": "bad"}, {"impressions": [1]}):
            with pytest.raises(ValueError, match="context field"):
                client.track("bad", context=context)
        client.track("valid", context={"locale": "en"})
        assert client.flush().accepted == 1
    assert len(requests) == 1
    assert requests[0][2]["batch"][0]["properties"]["event"] == "valid"

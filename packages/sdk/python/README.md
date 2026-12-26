# Aether Python ingestion

Install from this checkout with `python -m pip install ./packages/sdk/python`.
The SDK uses the Python 3.10+ standard library at runtime.

Use one client per device and session. Supply your intake base URL, the install
key and the site it belongs to. Keep server keys on the server.

```python
from aether_agentic import IngestionClient

with IngestionClient(endpoint, key, site_id=site, anonymous_id=device_id,
                     session_id=session_id) as client:
    # Call only in response to an explicit choice from this device.
    if visitor_accepted_analytics:
        client.grant(["analytics"])
    client.track("Opened catalog", {"section": "books"})
    health = client.flush()
    print(health.to_dict())
```

- `grant(purposes)` and `revoke(purposes)` update local consent and immediately
  submit anonymous device decisions. Use the constructor's `consent` mapping
  to restore existing choices without creating receipts. Defaults deny all purposes.
- `track(name, properties)` records a custom event. `observe(type, properties)`
  records a registry event. It also accepts an SDK-emittable `AgentEventEnvelope`.
  `enqueue(event)` accepts a `build_behavior_event` result with matching device
  and session IDs. Retain the original event ID and timestamp for retries.
- Events require every purpose. A blocked call returns `None`. A queued call
  returns the event ID. An unsupported context field or invalid context value
  raises `ValueError` before queuing. Put custom fields in `properties`. Revocation removes affected events from the buffer.
- The client flushes after 50 events, every five seconds while pending, and on
  context exit. `flush_interval=0` disables the timer. Size-triggered flushes,
  choices, explicit flushes and shutdown can block on HTTP.
- `flush()` returns accepted, duplicate, rejected, locally withheld and pending
  counts. Check `last_response` for the last batch's per-event reasons. A rejection
  is a final server decision. Missing confirmation raises `IngestionError` and
  leaves work in memory for retry. Timer errors are available in `last_error`.
  Use `flush()` to retry before exiting the process. A full queue raises `BufferError`.

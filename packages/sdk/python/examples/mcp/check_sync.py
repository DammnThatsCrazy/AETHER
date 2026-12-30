"""Simulate an interruption and restart using local Aether fixtures only."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from aether_agentic import read_source, sync_windows
from aether_agentic.feed_workflows import instant


async def main():
    plan = json.loads(Path(__file__).with_name("fixture.plan.json").read_text())
    pending = True
    reported = set()

    async def collect(name, case, window):
        nonlocal pending
        async for item in read_source(case, tenant_id="demo", window=window):
            key = (item["integration_id"], item["record_id"])
            if pending:
                pending = False
                print("Simulated interruption before acknowledging", name)
                return False
            assert key not in reported
            reported.add(key)
        return True

    with TemporaryDirectory() as root:
        for attempt in range(3):
            status = await sync_windows(
                Path(root) / "demo.sqlite3", plan, collect, tenant="demo", destination=None,
                base=Path(root), start=instant("2026-06-01T00:00:00Z"),
                stop=instant("2026-06-02T00:00:00Z"), hours=12,
            )
            print(json.dumps({"run": attempt + 1, "sources": status}))
            completed = [s["completed_windows"] for s in status]
            assert completed == ([1, 2], [1, 0], [0, 0])[attempt]
        assert len(reported) == 2
        print("Both reports delivered to the local example. No completed window repeated.")


if __name__ == "__main__":
    asyncio.run(main())

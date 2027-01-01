#!/usr/bin/env python3
"""Recognize a push whose exact content a pull request's `ci` run already passed.

Merging an up-to-date pull request gives `development` the same git tree the pull
request was verified on, so running every suite again proves nothing new. A passing
pull-request run publishes an artifact named after that tree and the files it
selected suites from; a push that finds one from a successful run may reuse it.

Anything short of an exact match (another tree, another file list, an expired
artifact, a run that did not succeed, a fork, any API error) means "not verified",
and the push is verified in full.

    python scripts/ci_verified_tree.py key --selection selection.json
    python scripts/ci_verified_tree.py find --selection selection.json --repo owner/name
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ".github/workflows/ci.yml"


def key(tree: str, changed_files: list[str]) -> str:
    """Name the evidence: suite selection depends only on the tree and this list."""
    digest = hashlib.sha256("\0".join(sorted(changed_files)).encode("utf-8")).hexdigest()
    return f"ci-verified-{tree}-{digest[:16]}"


def head_tree() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD^{tree}"], cwd=ROOT, check=True, capture_output=True, text=True,
    ).stdout.strip()


def _get(path: str) -> Any:
    request = urllib.request.Request(
        f"{os.environ.get('GITHUB_API_URL', 'https://api.github.com')}/{path}",
        headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def find(name: str, repo: str, get: Callable[[str], Any] = _get) -> str | None:
    """Return the URL of the successful pull-request run that verified `name`."""
    query = urllib.parse.urlencode({"name": name, "per_page": 20})
    for artifact in get(f"repos/{repo}/actions/artifacts?{query}").get("artifacts", []):
        if artifact.get("name") != name or artifact.get("expired") is not False:
            continue
        run = get(f"repos/{repo}/actions/runs/{int(artifact['workflow_run']['id'])}")
        if (
            str(run.get("path", "")).split("@")[0] == WORKFLOW
            and run.get("event") == "pull_request"
            and run.get("status") == "completed"
            and run.get("conclusion") == "success"
            and (run.get("head_repository") or {}).get("full_name") == repo
        ):
            return str(run["html_url"])
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("key", "find"))
    parser.add_argument("--selection", type=Path, required=True, help="output of scripts/ci_select.py")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"))
    args = parser.parse_args(argv)
    selection = json.loads(args.selection.read_text(encoding="utf-8"))
    name = key(head_tree(), selection["changed_files"])
    if args.command == "key":
        print(name)
        return 0
    try:
        url = find(name, args.repo)
    except Exception as exc:  # no evidence is never a failure: the push runs in full
        print(f"ci_verified_tree: lookup failed, verifying in full: {exc}", file=sys.stderr)
        url = None
    print(url or "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

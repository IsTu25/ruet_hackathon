"""Replay a Night JSON file against a running service and diff every graded field.

Usage: python tools/replay.py Night_Watch_Night_0.json http://localhost:8000 [--keep-session]

- "seq" deliveries are sent one at a time, waiting for each reply.
- consecutive "ooo" deliveries with the same block are sent concurrently in the wave's `order`,
  50 ms apart (grader stagger is <= 100 ms).
- session_id gets a random suffix so the same night can be replayed repeatedly (unless --keep-session).
Exit code 0 when every check passes.
"""

import argparse
import asyncio
import json
import sys
import uuid
from pathlib import Path

import httpx

GRADED = ("decision", "reason_codes", "matched_rules", "actions", "balance_after", "error")
STAGGER_S = 0.05


def group_deliveries(night: dict) -> list[list[dict]]:
    """Split deliveries into send groups: a single seq delivery, or one ooo block."""
    waves = night.get("waves", [])
    groups: list[list[dict]] = []
    for d in night["deliveries"]:
        if d["wave"] == "ooo" and groups and groups[-1][0]["wave"] == "ooo" \
                and groups[-1][0].get("block") == d.get("block"):
            groups[-1].append(d)
        else:
            groups.append([d])
    ordered = []
    for g in groups:
        if g[0]["wave"] == "ooo" and g[0].get("block") is not None and g[0]["block"] < len(waves):
            order = waves[g[0]["block"]]["order"]
            g = sorted(g, key=lambda d: order.index(d["event"]["seq"])
                       if d["event"]["seq"] in order else len(order))
        ordered.append(g)
    return ordered


def diff(expected_status: int, expected: dict, status: int, actual: dict) -> list[str]:
    problems = []
    if status != expected_status:
        problems.append(f"status {status} != {expected_status}")
    for key in GRADED:
        if key in expected and expected.get(key) != actual.get(key):
            problems.append(f"{key}: {actual.get(key)!r} != {expected[key]!r}")
    for name, value in (expected.get("facts") or {}).items():
        got = (actual.get("facts") or {}).get(name)
        if got != value:
            problems.append(f"facts.{name}: {got!r} != {value!r}")
    return problems


async def send(http: httpx.AsyncClient, url: str, event: dict, delay: float) -> tuple[int, dict]:
    await asyncio.sleep(delay)
    resp = await http.post(f"{url}/decide", json=event, timeout=10)
    try:
        return resp.status_code, resp.json()
    except ValueError:
        return resp.status_code, {"_raw": resp.text[:200]}


async def replay(path: Path, url: str, keep_session: bool) -> int:
    night = json.loads(path.read_text())
    suffix = "" if keep_session else "-" + uuid.uuid4().hex[:6]
    passed = failed = 0
    async with httpx.AsyncClient() as http:
        for group in group_deliveries(night):
            events = [{**d["event"], "session_id": d["event"]["session_id"] + suffix} for d in group]
            results = await asyncio.gather(*(send(http, url, e, i * STAGGER_S)
                                             for i, e in enumerate(events)))
            for d, (status, body) in zip(group, results):
                problems = diff(d["status"], d["body"], status, body)
                seq, kind = d["event"]["seq"], d["event"]["type"]
                if problems:
                    failed += 1
                    print(f"FAIL seq {seq} {kind}: " + "; ".join(problems))
                else:
                    passed += 1
                    print(f"ok   seq {seq} {kind}")
    print(f"\n{night.get('night', path.name)}: {passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("night", type=Path)
    parser.add_argument("url")
    parser.add_argument("--keep-session", action="store_true")
    args = parser.parse_args()
    sys.exit(asyncio.run(replay(args.night, args.url.rstrip("/"), args.keep_session)))


if __name__ == "__main__":
    main()

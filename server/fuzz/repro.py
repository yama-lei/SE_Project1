"""复现 fuzz/crashes/ 里保存的崩溃样例：python fuzz/repro.py [文件...]"""
from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path

from fastapi import HTTPException

from harness import CRASH_DIR, make_client  # harness 会把 server/ 加进 sys.path
from app.services import amount_to_cents, to_beijing  # pylint: disable=wrong-import-order


def main() -> int:
    files = [Path(p) for p in sys.argv[1:]] or sorted(CRASH_DIR.glob("*.json"))
    client, headers, book = make_client()
    still_crashing = 0
    for path in files:
        case = json.loads(path.read_text())
        req = case["request"]
        try:
            if case["target"] == "amount_to_cents":
                try:
                    amount_to_cents(req["raw"])
                except HTTPException:
                    pass
                result = "ok"
            else:
                url = req["url"].replace("/books/1/", f"/books/{book}/")
                kw = {k: v for k, v in req.items() if k in ("params", "json")}
                r = client.request(req["method"], url, headers=headers, **kw)
                result = f"HTTP {r.status_code}"
                if case["target"] == "create_record_time" and r.status_code == 200:
                    rid = r.json()["id"]
                    items = client.get(
                        f"/books/{book}/records", params={"limit": 200}, headers=headers
                    ).json()["items"]
                    stored = next(i["occurred_at"] for i in items if i["id"] == rid)
                    sent = datetime.datetime.fromisoformat(kw["json"]["occurred_at"])
                    expected = to_beijing(sent).isoformat()
                    if stored != expected:
                        raise AssertionError(f"存成 {stored}，应为 {expected}")
                    result += f"，存为 {stored}（正确）"
        except Exception as exc:  # pylint: disable=broad-exception-caught
            result = f"崩溃：{exc!r}"
            still_crashing += 1
        print(f"{path.name}: {result}")
    return 1 if still_crashing else 0


if __name__ == "__main__":
    sys.exit(main())

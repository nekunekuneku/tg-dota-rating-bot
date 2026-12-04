"""Download OpenDota's pub benchmarks (per hero: curves and medians) and pick counts, for build_role_factors.py.

    python scripts/fetch_pub_benchmarks.py OUT.json
"""

import json
import sys
import time
import urllib.request

BASE = "https://api.opendota.com/api"


def get(path: str):
    req = urllib.request.Request(BASE + path, headers={"User-Agent": "dota-verdict-bot"})  # the default UA is blocked
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            print(f"  {path}: retry {attempt + 1}: {e}", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    raise SystemExit(f"{path} keeps failing")


def main() -> None:
    stats = get("/heroStats")
    out = {"picks": {}, "medians": {}, "curves": {}}
    for h in stats:
        out["picks"][h["id"]] = h.get("pub_pick") or 0
        result = (get(f"/benchmarks?hero_id={h['id']}") or {}).get("result") or {}
        out["curves"][h["id"]] = result
        out["medians"][h["id"]] = {
            k: next((p["value"] for p in pts if abs(p["percentile"] - 0.5) < 1e-6), None) for k, pts in result.items()
        }
        time.sleep(1.1)  # OpenDota's free tier allows 60 requests a minute
    with open(sys.argv[1], "w") as f:
        json.dump(out, f)
    print(f"{len(out['medians'])} heroes", file=sys.stderr)


if __name__ == "__main__":
    main()

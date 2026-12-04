"""Download recent parsed pro games from OpenDota's SQL explorer (one row per player).

    python scripts/fetch_pro_rows.py OUT.json [DAYS]

Fetches in 10-day chunks so each explorer query stays small. Used by
build_role_factors.py.
"""

import json
import sys
import time
import urllib.parse
import urllib.request

SQL = """
SELECT pm.match_id, pm.player_slot, pm.hero_id, pm.lane_role, pm.is_roaming,
       pm.gold_per_min, pm.xp_per_min, pm.last_hits, pm.hero_damage, pm.tower_damage,
       pm.hero_healing, pm.net_worth, pm.lh_t[11] AS lh10, m.duration
FROM player_matches pm JOIN matches m USING (match_id)
WHERE m.start_time >= {start} AND m.start_time < {end}
  AND m.duration >= 900 AND pm.lane_role IS NOT NULL
"""


def query(sql: str) -> list[dict]:
    url = "https://api.opendota.com/api/explorer?sql=" + urllib.parse.quote(sql)
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "dota-verdict-bot"})  # the default UA is blocked
            with urllib.request.urlopen(req, timeout=120) as r:
                body = json.load(r)
            if body.get("err"):
                raise RuntimeError(body["err"])
            return body["rows"]
        except Exception as e:  # noqa: BLE001
            print(f"  retry {attempt + 1}: {e}", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    raise SystemExit("explorer keeps failing")


def main() -> None:
    out, days = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 60
    now = int(time.time())
    rows = []
    for i in range(0, days, 10):
        end, start = now - i * 86400, now - min(i + 10, days) * 86400
        chunk = query(SQL.format(start=start, end=end))
        print(f"days {i}-{i + 10}: {len(chunk)} rows", file=sys.stderr)
        rows += chunk
    with open(out, "w") as f:
        json.dump(rows, f)


if __name__ == "__main__":
    main()

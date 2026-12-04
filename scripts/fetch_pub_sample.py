"""Download a sample of pub games (every player, with positions) for build_role_factors.py.

    python scripts/fetch_pub_sample.py friends.json OUT.json [N]

Takes N (default 400) normal-mode games from the roster's last 180 days. Nine
of the ten players in each are usually strangers at the same bracket, so this
is how pubs at that level actually go.
"""

import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot.scoring import ROLE_KEYS, infer_positions, is_radiant  # noqa: E402
from fetch_pub_benchmarks import get  # noqa: E402

NORMAL_MODES = {1, 2, 3, 4, 16, 22}  # all pick, captains, random draft, single draft, captains draft, ranked all pick


def main() -> None:
    roster = json.load(open(sys.argv[1]))
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 400
    ids = set()
    for f in roster:
        for m in get(f"/players/{f['id']}/matches?date=180&significant=0&project=game_mode") or []:
            if m.get("game_mode") in NORMAL_MODES:
                ids.add(m["match_id"])
        time.sleep(1.1)
    picked = random.Random(0).sample(sorted(ids), min(n, len(ids)))
    print(f"{len(ids)} games, fetching {len(picked)}", file=sys.stderr)
    rows = []
    for i, mid in enumerate(picked):
        try:
            m = get(f"/matches/{mid}")
        except SystemExit as e:  # one broken match shouldn't sink the sample
            print(f"  skipping {mid}: {e}", file=sys.stderr)
            continue
        finally:
            time.sleep(1.1)
        players = (m or {}).get("players") or []
        if len(players) != 10 or (m.get("duration") or 0) < 900:
            continue
        mins = m["duration"] / 60
        pos = {**infer_positions([p for p in players if is_radiant(p)], mins),
               **infer_positions([p for p in players if not is_radiant(p)], mins)}  # fmt: skip
        for p in players:
            b = p.get("benchmarks") or {}
            raw = {k: b[k]["raw"] for k in ROLE_KEYS if (b.get(k) or {}).get("raw") is not None}
            pct = {k: b[k]["pct"] for k in ROLE_KEYS if (b.get(k) or {}).get("pct") is not None}
            rows.append({"match_id": mid, "hero_id": p.get("hero_id"), "pos": pos[p["player_slot"]][0], "raw": raw, "pct": pct})
        if i % 50 == 49:
            print(f"  {i + 1}/{len(picked)}", file=sys.stderr)
    with open(sys.argv[2], "w") as f:
        json.dump(rows, f)
    print(f"{len(rows)} players", file=sys.stderr)


if __name__ == "__main__":
    main()

"""Compare two role_factors.py tables: how much the per-position adjustment moved.

    git show HEAD:bot/role_factors.py > old.py
    python scripts/compare_role_factors.py old.py bot/role_factors.py
"""

import json
import runpy
import statistics
import sys
import urllib.request

POS_STATS = ("gold_per_min", "last_hits_per_min", "hero_damage_per_min")


def hero_names() -> dict[int, str]:
    try:
        req = urllib.request.Request("https://api.opendota.com/api/heroes", headers={"User-Agent": "dota-verdict-bot"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return {h["id"]: h["localized_name"] for h in json.load(r)}
    except Exception:  # noqa: BLE001
        return {}


def main() -> None:
    old = runpy.run_path(sys.argv[1])["RATIO"]
    new = runpy.run_path(sys.argv[2])["RATIO"]
    names = hero_names()
    print(f"heroes: {len(old)} -> {len(new)}; added {sorted(set(new) - set(old))}, dropped {sorted(set(old) - set(new))}")
    moves = []
    for h in set(old) & set(new):
        for stat in POS_STATS:
            for p in range(5):
                a, b = old[h].get(stat), new[h].get(stat)
                if a and b:
                    moves.append((b[p] / a[p], names.get(h, h), stat, p + 1, a[p], b[p]))
    change = [abs(m[0] - 1) for m in moves]
    print(f"ratio change: median {statistics.median(change):.1%}, 90th pct {sorted(change)[len(change) * 9 // 10]:.1%}")
    print("biggest moves (ratio up = that hero/position is judged harder):")
    for m in sorted(moves, key=lambda m: -abs(m[0] - 1))[:15]:
        print(f"  {m[1]:20} pos {m[3]} {m[2]:20} {m[4]:.2f} -> {m[5]:.2f}")


if __name__ == "__main__":
    main()

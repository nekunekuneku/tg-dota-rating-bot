"""Build bot/role_factors.py: how each position's numbers compare with the hero's usual games.

    python scripts/fetch_pro_rows.py rows.json 180
    python scripts/fetch_pub_benchmarks.py pub.json
    python scripts/build_role_factors.py rows.json pub.json > bot/role_factors.py

OpenDota's benchmarks are per hero, not per position, so they describe the
hero's usual role in pubs: an offlane Void is compared with (mostly carry) Voids.

1. From pro games (positions worked out the same way the bot does), fit
   value ≈ hero level × position factor for each stat. The factor says how much
   each position gets (pos 1 = 1.0); the hero level is what a pos 1 would get
   on that hero. Where a hero has enough games at a position, its own number
   there is blended in.
2. How a hero is played in pubs isn't public, but its pub benchmark median
   divided by its level tells how "core" its usual pub game is, up to one
   overall pubs-vs-pros scale. That scale is fixed by the fact that pubs, over
   all picks, have one of each position per team.

The ratio for hero h at position p is (what p gets on h) / (h's usual pub game).
The scorer divides a player's number by it before looking it up on the hero's
benchmark curve. Heroes with too few pro games get no ratio (no adjustment).
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot.scoring import infer_positions  # noqa: E402

STATS = ("gold_per_min", "xp_per_min", "last_hits_per_min", "hero_damage_per_min", "tower_damage")
MIN_HERO_GAMES = 30  # heroes with fewer games use the all-hero position mix
PRIOR = 40  # games at a hero+position before its own numbers count half


def stats(r: dict) -> dict[str, float]:
    mins = max(1.0, (r["duration"] or 0) / 60)
    return {
        "gold_per_min": float(r["gold_per_min"] or 0),
        "xp_per_min": float(r["xp_per_min"] or 0),
        "last_hits_per_min": float(r["last_hits"] or 0) / mins,
        "hero_damage_per_min": float(r["hero_damage"] or 0) / mins,
        "tower_damage": float(r["tower_damage"] or 0),
    }


def positions(rows: list[dict]) -> list[tuple[int, int, dict]]:
    """[(hero, position, stats)] for full teams."""
    teams = defaultdict(list)
    for r in rows:
        teams[(r["match_id"], r["player_slot"] < 128)].append(r)
    out = []
    for team in teams.values():
        if len(team) != 5:
            continue
        players = [
            {**r, "lh_t": [0] * 10 + [r["lh10"]] if r.get("lh10") is not None else None}
            for r in team
        ]
        pos = infer_positions(players, (team[0]["duration"] or 0) / 60)
        out += [(r["hero_id"], pos[r["player_slot"]][0], stats(r)) for r in team]
    return out


def fit(data: list[tuple[int, int, dict]], stat: str) -> tuple[dict[int, float], dict[int, float]]:
    """value ≈ level[hero] × factor[pos], by alternating ratio-of-sums (works with zeros)."""
    level = defaultdict(lambda: 1.0)
    factor = {p: 1.0 for p in range(1, 6)}
    for _ in range(30):
        num, den = defaultdict(float), defaultdict(float)
        for h, p, s in data:
            num[h] += s[stat]
            den[h] += factor[p]
        level = {h: num[h] / den[h] if den[h] else 0.0 for h in num}
        num, den = defaultdict(float), defaultdict(float)
        for h, p, s in data:
            num[p] += s[stat]
            den[p] += level[h]
        factor = {p: num[p] / den[p] if den[p] else 1.0 for p in range(1, 6)}
        top = factor[1] or 1.0
        factor = {p: f / top for p, f in factor.items()}  # pos 1 = 1.0
    return dict(level), factor


def main() -> None:
    rows = json.load(open(sys.argv[1]))
    pub = json.load(open(sys.argv[2]))
    picks = {int(h): n for h, n in pub["picks"].items()}
    medians = {int(h): m for h, m in pub["medians"].items()}
    data = positions(rows)
    games = defaultdict(lambda: defaultdict(int))
    for h, p, _ in data:
        games[h][p] += 1
    factors, levels = {}, {}
    for stat in STATS:
        levels[stat], factors[stat] = fit(data, stat)
    sums = defaultdict(lambda: defaultdict(float))  # (hero, stat) -> pos -> sum
    for h, p, s in data:
        for stat in STATS:
            sums[(h, stat)][p] += s[stat]

    heroes = [h for h in sorted(games) if sum(games[h].values()) >= MIN_HERO_GAMES and medians.get(h)]
    # How "core" each hero's usual pub game is: pub median / pro level, scaled so that
    # over all pub picks the average is the average position factor.
    usual = {}
    for stat in STATS:
        f = factors[stat]
        x = {h: medians[h][stat] / levels[stat][h] for h in heroes if medians[h].get(stat) and levels[stat].get(h)}
        weight = sum(picks.get(h, 0) for h in x) or 1
        scale = sum(picks.get(h, 0) * v for h, v in x.items()) / weight / (sum(f.values()) / 5)
        lo, hi = min(f.values()), max(f.values())
        usual[stat] = {h: min(hi, max(lo, v / scale)) for h, v in x.items()}

    table = {}
    for h in heroes:
        per = {}
        for stat in STATS:
            if h not in usual[stat]:
                continue
            f = factors[stat]
            ratios = []
            for p in range(1, 6):
                at_p = f[p]
                n = games[h][p]
                if n and levels[stat][h] > 0:
                    w = n / (n + PRIOR)
                    at_p = (1 - w) * at_p + w * (sums[(h, stat)][p] / n) / levels[stat][h]
                ratios.append(round(max(0.05, at_p / usual[stat][h]), 2))
            per[stat] = tuple(ratios)
        if per:
            table[h] = per
    core = usual["gold_per_min"]
    f = factors["gold_per_min"]
    for h in sorted(core, key=core.get):
        print(f"hero {h:4} pub core-ness {(core[h] - min(f.values())) / (max(f.values()) - min(f.values())):.2f}", file=sys.stderr)

    print('"""Per-position adjustment for hero benchmarks. Generated by scripts/build_role_factors.py; don\'t edit.')
    print()
    print(f"From {len(data) // 10} parsed pro games (OpenDota explorer, 180 days to {date.today()})")
    print("and OpenDota's pub benchmarks.")
    print("RATIO[hero][stat][pos - 1] = what that position gets on the hero / what the hero's usual games get.")
    print("POSITION_FACTOR (pos 1 = 1.0) is the all-hero version, for reference. Heroes missing from RATIO get no adjustment.")
    print('"""')
    print()
    print("POSITION_FACTOR: dict[str, tuple[float, ...]] = {")
    for stat in STATS:
        print(f'    "{stat}": {tuple(round(factors[stat][p], 2) for p in range(1, 6))},')
    print("}")
    print()
    print("RATIO: dict[int, dict[str, tuple[float, ...]]] = {")
    for h, per in table.items():
        inner = ", ".join(f'"{k}": {v}' for k, v in per.items())
        print(f"    {h}: {{{inner}}},")
    print("}  # fmt: skip")


if __name__ == "__main__":
    main()

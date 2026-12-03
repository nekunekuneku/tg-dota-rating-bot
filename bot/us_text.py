"""The words for /us: a story card and chapters built from us.Story.

Lines are picked with a stable hash (names + chapter + number of games), so the
same card says the same thing until you play another game together. Edit or
add lines freely; {placeholders} are filled from the numbers next to them.
"""

from __future__ import annotations

import zlib

from .render import escape
from .us import COND_FAMILY, DAYS, PASSENGER, ROBBED, Rec, Story, local, predict

CHAPTERS = [
    ("h", "🦸 Heroes"),
    ("n", "😈 Nemesis"),
    ("w", "⚖️ Win/Lose"),
    ("t", "🤝 Together?"),
    ("c", "🎒 Carries"),
    ("a", "🏅 Awards"),
    ("s", "🔥 Streaks"),
    ("r", "⚔️ Rivalry"),
]

MIN_GAMES = 3


def pick(lines: list[str], *seed) -> str:
    return lines[zlib.crc32("|".join(map(str, seed)).encode()) % len(lines)]


def names(s: Story) -> str:
    n = [f"<b>{escape(x)}</b>" for x in s.names]
    return " + ".join(n) if len(n) == 2 else ", ".join(n[:-1]) + " + " + n[-1]


def you(n: int) -> str:
    return {2: "you two", 3: "you three"}.get(n, f"the {n} of you")


def hero(heroes: dict[int, str], hid: int) -> str:
    return escape(heroes.get(hid, f"Hero #{hid}"))


def day(ts: int) -> str:
    t = local(ts)
    return f"{t:%a} {t.day} {t:%b}"


def span(a: int, b: int) -> str:
    return day(a) if local(a).date() == local(b).date() else f"{day(a)} – {day(b)}"


def k(gold: int) -> str:
    return f"{gold / 1000:.0f}k"


def say(s: Story, chapter: str, lines: list[str], **v) -> str:
    """One flavour line, filled in and in italics."""
    return "<i>" + pick(lines, *s.names, chapter, s.record.n, *v.values()).format(**v) + "</i>"


# -- the record ------------------------------------------------------------------

RECORD = [
    (60, [
        "{pct}%. Genuinely good together. Nobody tell the matchmaker",
        "{pct}% together. Keep queueing and never change anything, including your socks",
        "{pct}%. The MMR actually goes up when you queue together. Who knew that was possible",
    ]),
    (53, [
        "More wins than losses. Not a dynasty, but the MMR points the right way",
        "{pct}%. Better than a coin flip, and a coin can't type gg",
        "Slightly winning. The kind of record you screenshot and crop carefully",
    ]),
    (47, [
        "{pct}%. A coin flip would do the same job and never tilt",
        "Six months of games and the MMR has barely moved. A treadmill with heroes",
        "Perfectly balanced. Every win paid back with a loss, as all things should be",
    ]),
    (40, [
        "Losing more than winning. Together you're a slow leak",
        "{l} losses. The queue button has been a mistake {l} times",
        "{pct}%. Not a disaster, just a long, slow decline with good banter",
    ]),
    (0, [
        "{pct}%. That's not a duo, that's a support group",
        "Statistically, the problem is queueing together",
        "{pct}% together. The enemy team should be sending thank-you cards",
    ]),
]  # fmt: skip


def record_line(s: Story) -> str:
    r = s.record
    lines = next(lines for floor, lines in RECORD if r.pct >= floor)
    return say(s, "rec", lines, pct=r.pct, w=r.w, l=r.l)


# -- better together? -----------------------------------------------------------

TOGETHER_BETTER = [
    "You win more together than apart. Whatever you're doing in voice, keep doing it",
    "Better together by {diff} points. Disgusting, but true",
    "Together beats apart by {diff} points. Rare for this friend group",
]
TOGETHER_WORSE = [
    "{all} win more without the others. Maybe stop queueing together. (You won't)",
    "Together you're {diff} points worse. The friendship is costing MMR",
    "You're each other's biggest problem: {diff} points worse together",
]
TOGETHER_MIXED = [
    "{up} wins more with company ({upt}% vs {upa}% apart). {down} wins less. Someone's being carried, and someone's paying for it",
    "Good deal for {up} ({upa}% → {upt}%), bad deal for {down} ({downa}% → {downt}%). One of you is a backpack",
]
TOGETHER_SAME = [
    "Together or apart, about the same. You're not helping each other. Not hurting either",
    "Same win rate together as apart. The friendship is MMR-neutral",
]


def together_verdict(s: Story) -> str | None:
    apart = {f.name: s.apart[f.account_id] for f in s.friends if s.apart[f.account_id].n >= 5}
    if not apart:
        return None
    t = s.record.pct
    pcts = {n: r.pct for n, r in apart.items()}
    if t >= max(pcts.values()) + 4:
        return say(s, "tog", TOGETHER_BETTER, diff=t - max(pcts.values()))
    if t <= min(pcts.values()) - 4:
        everyone = "Both of you" if len(s.friends) == 2 else f"All {len(s.friends)} of you"
        return say(s, "tog", TOGETHER_WORSE, diff=min(pcts.values()) - t, all=everyone)
    up = max(pcts, key=lambda n: t - pcts[n])
    down = min(pcts, key=lambda n: t - pcts[n])
    if t - pcts[up] >= 4 and pcts[down] - t >= 4:
        return say(
            s, "tog", TOGETHER_MIXED,
            up=escape(up), upt=t, upa=pcts[up], down=escape(down), downt=t, downa=pcts[down],
        )  # fmt: skip
    return say(s, "tog", TOGETHER_SAME)


PLUS_LUCKY = [
    "lucky charm. Invite more often",
    "the win rate goes up when {name} shows up. Suspicious",
    "{name} joins, you win. Simple",
]
PLUS_CURSED = [
    "the win rate drops when {name} joins. Just saying",
    "a third wheel with a hero",
    "{name} brings snacks and losses",
]


JUST_BAD = ["without a babysitter it falls apart", "you need adult supervision", "the friends who join are doing the work"]
JUST_GOOD = ["extra friends just get in the way", "best when it's only you. Keep it that way"]


def plus_line(s: Story, name: str, r: Rec) -> str:
    line = f"+ {escape(name)}: {r} ({r.pct}%)"
    if r.n >= 5 and r.pct >= s.record.pct + 10:
        line += " — " + say(s, "plus", PLUS_LUCKY, name=escape(name))
    elif r.n >= 5 and r.pct <= s.record.pct - 10:
        line += " — " + say(s, "plus", PLUS_CURSED, name=escape(name))
    return line


# -- heroes ----------------------------------------------------------------------

BEST_PICK = [
    "{name} on {hero}: {rec}. First-pick it and nobody argues",
    "{hero} in {name}'s hands: {rec}. Lock it in",
    "{name}'s {hero} is {rec}. The one draft decision nobody needs to discuss",
]
NEVER_AGAIN = [
    "{name} on {hero}: {rec}. Ban it yourselves",
    "{name}'s {hero}: {rec}. Some heroes are a phase. This one should end",
    "{name} keeps picking {hero} ({rec}). Hope is not a strategy",
    "{hero} by {name}: {rec}. The enemy sees it in the draft and relaxes",
]
COMFORT_BAD = [
    "comfort pick, uncomfortable results",
    "picked out of habit, lost out of habit",
    "the hero {name} goes back to, like an ex",
]
BEST_COMBO = [
    "{combo}: {rec}. Write it down, put it on the fridge",
    "{combo}: {rec}. Draft this and go make a cup of tea",
    "{combo}: {rec}. Peak teamwork",
]
WORST_COMBO = [
    "{combo}: {rec}. Never again. Never",
    "{combo}: {rec}. Two good ideas that cancel out",
    "{combo}: {rec}. A combo in the sense that a car crash is a combo",
]


def _min_games(recs: list[Rec]) -> int:
    """3 games when there's enough data, 2 when there isn't."""
    return 3 if sum(1 for r in recs if r.n >= 3) >= 2 else 2


def best_picks(s: Story) -> list[tuple[str, int, Rec]]:
    out = []
    for f in s.friends:
        recs = s.heroes[f.account_id]
        m = _min_games(list(recs.values()))
        out += [(f.name, hid, r) for hid, r in recs.items() if r.n >= m]
    return out


def never_again(s: Story) -> tuple[str, int, Rec] | None:
    bad = [t for t in best_picks(s) if t[2].rate <= 0.34]
    return min(bad, key=lambda t: (t[2].rate, -t[2].n)) if bad else None


def best_pick(s: Story) -> tuple[str, int, Rec] | None:
    good = [t for t in best_picks(s) if t[2].rate >= 0.6]
    return max(good, key=lambda t: (t[2].z(s.base), t[2].n)) if good else None


def combos(s: Story, heroes: dict[int, str]) -> tuple[tuple[str, Rec] | None, tuple[str, Rec] | None]:
    rows = [(" + ".join(hero(heroes, h) for h in c), r) for c, r in s.combos.items() if r.n >= 2]
    best = max((t for t in rows if t[1].rate >= 0.6), key=lambda t: (t[1].rate, t[1].n), default=None)
    worst = min((t for t in rows if t[1].rate <= 0.34), key=lambda t: (t[1].rate, -t[1].n), default=None)
    return best, worst


def heroes_chapter(s: Story, heroes: dict[int, str]) -> list[str]:
    lines = []
    for f in s.friends:
        recs = s.heroes[f.account_id]
        m = _min_games(list(recs.values()))
        enough = [(hid, r) for hid, r in recs.items() if r.n >= m]
        lines.append(f"<b>{escape(f.name)}</b>")
        good = sorted((t for t in enough if t[1].rate >= 0.5), key=lambda t: (-t[1].rate, -t[1].n))[:3]
        if good:
            lines.append("  ✅ " + " · ".join(f"{hero(heroes, h)} {r}" for h, r in good))
        most = max(recs.items(), key=lambda t: t[1].n, default=None)
        if most and most[1].n >= 4:
            line = f"  🔁 Comfort pick: {hero(heroes, most[0])} ×{most[1].n} ({most[1]})"
            if most[1].rate < 0.45:
                line += " — " + say(s, "comfort" + f.name, COMFORT_BAD, name=escape(f.name))
            lines.append(line)
        bad = sorted((t for t in enough if t[1].rate <= 0.34), key=lambda t: (t[1].rate, -t[1].n))[:2]
        if bad:
            lines.append("  🚫 Never again: " + " · ".join(f"{hero(heroes, h)} {r}" for h, r in bad))
        b = bench(s, f.account_id)
        if b:
            (sh, sr), (gh, gr) = b
            lines.append(
                f"  🪑 {hero(heroes, sh)} {sr} in {sr.n} games, {hero(heroes, gh)} {gr} in {gr.n}. "
                + say(s, "bench" + f.name, BENCH, gem=hero(heroes, gh), name=escape(f.name))
            )
        dl = drought_line(s, f.account_id, heroes)
        if dl:
            lines.append("  🏜 " + dl)
        if not (good or bad or (most and most[1].n >= 4)):
            lines.append("  " + say(s, "nohero" + f.name, ["A different hero every game. Impossible to scout, impossible to judge"]))
    best, worst = combos(s, heroes)
    if best or worst:
        lines.append("")
    if best:
        lines.append("🧩 " + say(s, "combo+", BEST_COMBO, combo=best[0], rec=str(best[1])))
    if worst:
        lines.append("💔 " + say(s, "combo-", WORST_COMBO, combo=worst[0], rec=str(worst[1])))
    return lines


BENCH = [
    "{gem} is on the bench, crying",
    "Pick {gem}. Please",
    "{gem} is warmed up on the sideline and never gets subbed in",
]
DROUGHT = [
    "That's not a comfort pick, that's a hostage situation",
    "Hope springs eternal",
    "At some point it's a personality, not a pick",
]
NEVER_WON = ["Not one win. Still picking it", "Zero wins. The definition of insanity, on {hero}"]


def bench(s: Story, aid: int):
    """(the hero they spam and lose on, the one they win on and rarely pick), together."""
    recs = s.heroes[aid]
    spam = max(((h, r) for h, r in recs.items() if r.n >= 5 and r.rate < 0.5), key=lambda t: t[1].n, default=None)
    if not spam:
        return None
    gems = [(h, r) for h, r in recs.items() if r.n >= 3 and r.rate >= 0.7 and r.n < spam[1].n]
    gem = max(gems, key=lambda t: (t[1].rate, t[1].n), default=None)
    return (spam, gem) if gem else None


def drought_line(s: Story, aid: int, heroes: dict[int, str]) -> str | None:
    """'Last Pudge win: 147 days ago, 19 Pudge games since' (all their games, not just together)."""
    p = s.profiles.get(aid)
    if not p or not p.drought:
        return None
    h, last_win, n = p.drought
    name = hero(heroes, h)
    if last_win is None:
        return f"0–{n} on {name} in 6 months (all games). " + say(s, "never" + p.name, NEVER_WON, hero=name)
    days = int((s.now - last_win) // 86400)
    return f"Last {name} win: {days} days ago, {n} {name} losses since (all games). " + say(s, "dry" + p.name, DROUGHT)


# -- nemesis ----------------------------------------------------------------------

NEMESIS = [
    "{hero} has your number: {rec}. Ban it, every game, forever",
    "Enemy picks {hero}, you go {rec}. Might as well type gg in the draft",
    "{hero} on the other team: {rec}. That's not a hero, that's a nemesis",
    "{rec} against {hero}. Somewhere, a {hero} player is thanking you for the MMR",
]
FREE_WIN = [
    "{hero} on their team? {rec}. Free MMR",
    "You eat {hero} for breakfast ({rec})",
    "{rec} against {hero}. Whoever picks it into you deserves it",
]


def nemesis_rows(s: Story) -> tuple[list[tuple[int, Rec]], list[tuple[int, Rec]]]:
    m = 4 if sum(1 for _, r in s.nemesis if r.n >= 4) >= 3 else 3
    rows = [t for t in s.nemesis if t[1].n >= m]
    worst = sorted((t for t in rows if t[1].rate < 0.4), key=lambda t: (t[1].rate, -t[1].n))[:4]
    best = sorted((t for t in rows if t[1].rate >= 0.75), key=lambda t: (-t[1].rate, -t[1].n))[:3]
    return worst, best


def nemesis_chapter(s: Story, heroes: dict[int, str]) -> list[str]:
    worst, best = nemesis_rows(s)
    if not s.nemesis:
        return ["OpenDota didn't send the enemy heroes. Try again later."]
    lines = []
    if worst:
        lines.append("<b>Can't beat</b>")
        lines += [f"  {hero(heroes, h)} {r} ({r.pct}%)" for h, r in worst]
        h, r = worst[0]
        lines.append(say(s, "nem", NEMESIS, hero=hero(heroes, h), rec=str(r), pct=r.pct))
    else:
        lines.append(say(s, "nem0", ["No enemy hero you can't handle. Annoyingly well-rounded"]))
    if best:
        lines += ["", "<b>Free wins</b>"]
        lines += [f"  {hero(heroes, h)} {r}" for h, r in best]
        h, r = best[0]
        lines.append(say(s, "free", FREE_WIN, hero=hero(heroes, h), rec=str(r)))
    lines += ["", "<i>Ranked and normal games together, 3+ games against the hero.</i>"]
    return lines


# -- how you win, how you lose ---------------------------------------------------

LENGTH_LINES = {
    ("under 25 min", False): [
        "When you lose, you lose fast. Stomped, ff, next",
        "Under 25 minutes is where you get flattened. Rough starts, early gg",
    ],
    ("under 25 min", True): [
        "When it's going well, you end it. Respect",
        "Fast games are your games. Snowball and leave",
    ],
    ("45+ min", False): [
        "The late game is not your friend. End it or eat it",
        "Past 45 minutes you fall apart. Their carry is farming, yours is arguing",
    ],
    ("45+ min", True): [
        "Out-late-game everyone. The scaling cores pay off",
        "Long games are yours. The enemy gets bored, you don't",
    ],
}
SIDE_LINES = [
    "{good} {grec} vs {bad} {brec}. Pray for {good}",
    "{grec} as {good}, {brec} as {bad}. The map has favourites",
]
SIDE_BOTH_BAD = [
    "{brec} as {bad}, {grec} as {good}. Bad on both sides of the river, worse on {bad}",
    "{bad} {brec}, {good} {grec}. No side of the map is safe, but {bad} is a disaster",
]
FEEDER = [
    "{name} dies {w:.1f} times in wins and {l:.1f} in losses. Count {name}'s deaths and you know the result",
    "{name}: {w:.1f} deaths in wins, {l:.1f} in losses. As {name} goes, so goes the game",
    "Losses come with an extra {gap:.1f} {name} deaths each. Not a coincidence",
]
THROWS = [
    "Lost from {lead} gold up. Nobody talks about it",
    "Up {lead} and lost. The ancient was right there",
    "{lead} gold ahead, then not. Classic",
]
COMEBACKS = ["Won from {deficit} gold down. Never ff", "Came back from {deficit} behind. The enemy threw harder"]


def length_insight(s: Story) -> tuple[float, str] | None:
    """The most telling game-length bucket: (strength, text)."""
    best = None
    for label, r in s.durations:
        if r.n < 4:
            continue
        z = r.z(s.base)
        if best is None or abs(z) > abs(best[0]):
            best = (z, label, r)
    if not best or abs(best[0]) < 0.8:
        return None
    z, label, r = best
    lines = LENGTH_LINES.get((label, z > 0)) or (
        ["That's where you win"] if z > 0 else ["That's where it goes wrong"]
    )
    return abs(z), f"{label.capitalize()}: {r} ({r.pct}%). " + say(s, "len", lines)


def side_insight(s: Story) -> tuple[float, str] | None:
    rad, dire = s.sides["Radiant"], s.sides["Dire"]
    if rad.n < 6 or dire.n < 6 or abs(rad.pct - dire.pct) < 12:
        return None
    good, bad = ("Radiant", "Dire") if rad.rate > dire.rate else ("Dire", "Radiant")
    g, b = s.sides[good], s.sides[bad]
    lines = SIDE_LINES if g.pct >= 50 else SIDE_BOTH_BAD
    return abs(g.z(s.base)) + abs(b.z(s.base)), say(s, "side", lines, good=good, bad=bad, grec=str(g), brec=str(b))


def feeder(s: Story) -> tuple[str, float, float] | None:
    if len(s.games) < 6:
        return None
    rows = [(f.name, *s.feeders[f.account_id]) for f in s.friends]
    name, w, lo = max(rows, key=lambda t: t[2] - t[1])
    return (name, w, lo) if lo - w >= 2 else None


COND_LINES = {
    ("goes 10+ kills", True): ["Feed {name} the kills and everyone eats", "{name} with kills is a different player"],
    ("goes 2 kills or fewer", False): [
        "No kills for {name}, no win for anyone",
        "A quiet {name} is a losing {name}",
        "{name} without kills is a spectator with a hero",
    ],
    ("dies 8+ times", False): [
        "Every {name} death is a step towards the defeat screen",
        "{name} feeding is the enemy's favourite strategy",
        "The enemy's win condition is {name}",
    ],
    ("has more deaths than kills", False): [
        "{name} going negative is the surest loss in Dota",
        "Once {name}'s deaths pass the kills, start queueing the next one",
        "Watch {name}'s KDA. When it goes negative, so does the MMR",
    ],
    ("gets under 10 assists", False): [
        "No {name} in the fights, no win",
        "{name} farming while the team fights. Classic",
        "The team fights 4v5 and {name} hears about it afterwards",
    ],
    ("dies 10+ times", False): [
        "{name} decides every game. {name} just doesn't get a say in which way",
        "Keep {name} alive. That's the whole strategy",
        "The enemy's win condition is {name}",
    ],
    ("dies 3 times or fewer", True): ["Keep {name} alive and the game wins itself", "An alive {name} is a winning {name}"],
    ("gets 20+ assists", True): ["{name} in every fight = a win", "When {name} shows up to fights, so do the wins"],
}


def conditions(s: Story, wins: bool | None = None) -> list[tuple[float, str]]:
    """'When Nick dies 10+ times, you're 3–11', strongest first; wins=True/False for one side only.

    Per friend, only the strongest line of each kind (kills, deaths, ...) is kept,
    so "dies 8+" and "dies 10+" don't both show.
    """
    best: dict[tuple, tuple[float, str, str, Rec]] = {}
    for name, label, r in s.conditions:
        if r.n < 4 or abs(r.pct - s.record.pct) < 12:
            continue
        z = r.z(s.base)
        if wins is not None and (z > 0) != wins:
            continue
        key = (name, COND_FAMILY.get(label, label), z > 0)
        if key not in best or abs(z) > best[key][0]:
            best[key] = (abs(z), name, label, r)
    out, used = [], set()
    for strength, name, label, r in sorted(best.values(), key=lambda t: -t[0]):
        z = r.z(s.base)
        lines = COND_LINES.get((label, z > 0)) or ["That's where the wins come from" if z > 0 else "That's where it goes wrong"]
        fresh = [x for x in lines if x not in used] or lines  # no joke twice on one page
        line = pick(fresh, *s.names, "cond", name, label, s.record.n)
        used.add(line)
        out.append((strength, f"When {escape(name)} {label}, you're {r} ({r.pct}%). <i>{line.format(name=escape(name))}</i>"))
    return out


def winlose_chapter(s: Story) -> list[str]:
    lines = []
    win, lose = conditions(s, wins=True)[:3], conditions(s, wins=False)[:3]
    if win:
        lines += ["<b>How you win</b>"] + [f"✅ {t}" for _, t in win] + [""]
    lines += ["<b>How you lose</b>"]
    lines += [f"❌ {t}" for _, t in lose] or ["<i>No single stat sinks you. You lose as a team, which is somehow worse.</i>"]
    lines += [""]
    lines += ["⏱ " + " · ".join(f"{label} {r}" for label, r in s.durations if r.n)]
    ins = length_insight(s)
    if ins:
        lines.append("   " + ins[1])
    rad, dire = s.sides["Radiant"], s.sides["Dire"]
    lines.append(f"🌗 Radiant {rad} · Dire {dire}")
    side = side_insight(s)
    if side:
        lines.append("   " + side[1])
    lines.append(f"💀 Deaths between {you(len(s.friends))}: {s.deaths['wins']:.0f} in wins, {s.deaths['losses']:.0f} in losses")
    fd = feeder(s)
    if fd:
        name, w, lo = fd
        lines.append("   " + say(s, "feed", FEEDER, name=escape(name), w=w, l=lo, gap=lo - w))
    if s.gold_games >= 5:
        lines.append(
            f"📉 Lost from {k(8000)}+ gold up: {len(s.throws)} · won from {k(8000)}+ down: {len(s.comebacks)} "
            f"<i>(last {s.gold_games} parsed games)</i>"
        )
        if s.throws:
            mid, lead = s.throws[0]
            lines.append(f"   {say(s, 'throw', THROWS, lead=k(lead))} (<code>{mid}</code>)")
        if s.comebacks:
            mid, deficit = s.comebacks[0]
            lines.append(f"   {say(s, 'comeback', COMEBACKS, deficit=k(deficit))} (<code>{mid}</code>)")
    return lines


# -- who carries who -------------------------------------------------------------

CARRY_BIG = [
    "{c} averages {a}, {p} {b}. {c} has been doing the carrying",
    "{c} drives, {p} sits in the back asking if we're there yet ({a} vs {b} average)",
    "{p} averages {b} next to {c}'s {a}. That's not teamwork, that's a carry and a backpack",
]
CARRY_SMALL = [
    "{c} edges it ({a} vs {b}). Not quite carrying, more like holding the bags",
    "{c} slightly ahead ({a} vs {b}). Close enough to argue about forever",
]
CARRY_EVEN = [
    "Averages within {gap} points. Equally responsible for everything, good and bad",
    "Dead even on average. Nobody gets to blame anybody. (You will anyway)",
]
DEPENDS = [
    "When {x} plays well you go {good}; when {x} doesn't, {bad}. The whole team runs on {x}'s mood",
    "Your results follow {x}: {good} when {x} turns up, {bad} when {x} doesn't",
    "{x} decides the game: {good} with a good {x}, {bad} with a bad one",
]


ROBBED_LINES = [
    "Carried {n} anchors uphill and still lost",
    "Did everything right. The other four had other plans",
    "Somewhere a teammate is still apologising",
]
PASSENGER_LINES = [
    "Free MMR, delivered",
    "Sat in the back, enjoyed the ride, took the MMR",
    "Won without playing. Honestly impressive",
]


def carry_order(s: Story):
    cs = [c for c in s.carries.values() if c.scores]
    return sorted(cs, key=lambda c: -c.avg)


def carry_verdict(s: Story) -> str | None:
    cs = carry_order(s)
    if s.rated < 5 or len(cs) < 2:
        return None
    c, p = cs[0], cs[-1]
    gap = c.avg - p.avg
    v = {"c": escape(c.name), "p": escape(p.name), "a": round(c.avg), "b": round(p.avg), "gap": round(gap)}
    if gap >= 8:
        return say(s, "carry", CARRY_BIG, **v)
    if gap >= 3:
        return say(s, "carry", CARRY_SMALL, **v)
    return say(s, "carry", CARRY_EVEN, **v)


def dependency(s: Story) -> str | None:
    best = None
    for c in s.carries.values():
        if c.good.n >= 3 and c.bad.n >= 3:
            gap = c.good.rate - c.bad.rate
            if best is None or gap > best[0]:
                best = (gap, c)
    if not best or best[0] < 0.3:
        return None
    c = best[1]
    return say(s, "dep", DEPENDS, x=escape(c.name), good=str(c.good), bad=str(c.bad))


def carries_chapter(s: Story) -> list[str]:
    if s.rated < 3:
        return ["Not enough rated games together yet."]
    lines = [f"<i>Last {s.rated} games together, rated like /last ({s.rated_wins}–{s.rated - s.rated_wins}).</i>", ""]
    for c in carry_order(s):
        bits = [f"avg <b>{round(c.avg)}</b>", f"best of you {c.top}×"]
        if c.win_scores and c.loss_scores:
            bits.append(f"{round(sum(c.win_scores) / len(c.win_scores))} in wins, {round(sum(c.loss_scores) / len(c.loss_scores))} in losses")
        if c.mvp:
            bits.append(f"⭐ MVP {c.mvp}×")
        if c.threw:
            bits.append(f"💀 Threw? {c.threw}×")
        if c.carried:
            bits.append(f"🎒 got carried {c.carried}×")
        lines.append(f"<b>{escape(c.name)}</b>: " + " · ".join(bits))
    lines.append("")
    robbed = max(s.carries.values(), key=lambda c: c.robbed)
    if robbed.robbed >= 2:
        lines.append(
            f"🥷 <b>Robbed</b>: {escape(robbed.name)} lost {robbed.robbed} games scoring {ROBBED}+. "
            + say(s, "robbed", ROBBED_LINES, name=escape(robbed.name), n=robbed.robbed)
        )
    bus = max(s.carries.values(), key=lambda c: c.passenger)
    if bus.passenger >= 2:
        lines.append(
            f"🚌 <b>Passenger</b>: {escape(bus.name)} won {bus.passenger} games scoring under {PASSENGER}. "
            + say(s, "bus", PASSENGER_LINES, name=escape(bus.name))
        )
    for line in (carry_verdict(s), dependency(s)):
        if line:
            lines.append(line)
    return lines


# -- streaks and cursed nights ---------------------------------------------------

WIN_RUN = ["Unstoppable, briefly", "The good old days", "Peak. It's been downhill since, probably"]
LOSS_RUN = [
    "{n} straight. Nobody suggested stopping. Nobody",
    "{n} in a row. At some point that's a lifestyle",
    "{n} losses back to back. The queue button needs a cooldown",
]
NOW_WIN = ["Don't change anything", "Ride it", "Nobody say the word 'streak' in voice"]
NOW_LOSS = ["Maybe tonight's a movie night", "Take a break. Or don't, and come back here", "It can only get better. (It can get worse)"]
BEST_NIGHT = ["Should've framed it", "The night everyone still brings up", "Couldn't miss"]
WORST_NIGHT = [
    "Nobody said 'last game' and meant it",
    "The night that shall not be named",
    "Every game, 'this one we win'. Every game, no",
]
TILT_BAD = [
    "That's tilt. After two losses, go to bed",
    "Two losses in a row and you queue angrier, not better",
    "The third game after two losses is a donation",
]
TILT_GOOD = ["Unusually mentally stable", "Losing twice makes you try harder. Should lose twice more often"]
TILT_SAME = ["Not tilted, just stubborn", "No tilt. No improvement either"]
LATE_BAD = ["'One more' is a lie", "The late-night games are where the MMR goes to die", "Know when to stop. You don't"]
LATE_GOOD = ["Slow starters. You warm up by game four", "The real game starts after three warm-ups"]
DAYPART_LINES = {
    ("after midnight", False): ["Nothing good happens after midnight, especially in Dota", "Go to sleep. The ladder will be there tomorrow"],
    ("after midnight", True): ["Night owls. The ladder is softer at 2 a.m.", "Everyone else is asleep and it shows"],
    ("in the morning", True): ["Morning Dota hits different. Fresh minds, fresh MMR"],
    ("in the morning", False): ["Morning Dota is a bad idea. Coffee first"],
}


def nights(s: Story):
    real = [x for x in s.sessions if x.rec.n >= 3]
    if not real:
        return None, None
    best = max(real, key=lambda x: (x.rec.w - x.rec.l, x.rec.w))
    worst = min(real, key=lambda x: (x.rec.w - x.rec.l, -x.rec.l))
    return (best if best.rec.w > best.rec.l else None), (worst if worst.rec.l > worst.rec.w else None)


def tilt(s: Story) -> tuple[float, str] | None:
    r = s.after_two_losses
    if r.n < 5:
        return None
    diff = r.pct - s.record.pct
    lines = TILT_BAD if diff <= -8 else TILT_GOOD if diff >= 8 else TILT_SAME
    return abs(r.z(s.base)), f"After two losses in a row, the next game: {r} ({r.pct}%). " + say(s, "tilt", lines)


def late_insight(s: Story) -> tuple[float, str] | None:
    late, early = s.late, s.early
    if late.n < 5 or early.n < 5 or abs(late.pct - early.pct) < 8:
        return None
    lines = LATE_BAD if late.rate < early.rate else LATE_GOOD
    return abs(late.z(s.base)), f"Game 4+ of a night: {late} ({late.pct}%), games 1–3: {early} ({early.pct}%). " + say(s, "late", lines)


def daypart_insight(s: Story) -> tuple[float, str] | None:
    rows = [(label, r) for label, r in s.dayparts if r.n >= 5]
    if not rows:
        return None
    label, r = max(rows, key=lambda t: abs(t[1].z(s.base)))
    z = r.z(s.base)
    if abs(z) < 1.0:
        return None
    lines = DAYPART_LINES.get((label, z > 0), ["Your time to play" if z > 0 else "Maybe don't play then"])
    return abs(z), f"{label.capitalize()}: {r} ({r.pct}%). " + say(s, "part", lines)


def weekday_line(s: Story) -> str | None:
    rows = [(d, r) for d, r in s.weekdays if r.n >= 5]
    if len(rows) < 2:
        return None
    best = max(rows, key=lambda t: (t[1].rate, t[1].n))
    worst = min(rows, key=lambda t: (t[1].rate, -t[1].n))
    if best[1].pct - worst[1].pct < 15:
        return None
    return f"📅 Best day: {best[0]} {best[1]} · worst: {worst[0]} {worst[1]}. <i>{worst[0]} are cursed.</i>"


def streaks_chapter(s: Story) -> list[str]:
    lines = []
    if s.win_streak.n >= 3:
        w = s.win_streak
        lines.append(f"🔥 Best run: {w.n} wins in a row ({span(w.start, w.end)}). " + say(s, "wrun", WIN_RUN))
    if s.loss_streak.n >= 3:
        lo = s.loss_streak
        lines.append(f"🧊 Worst run: {lo.n} losses in a row ({span(lo.start, lo.end)}). " + say(s, "lrun", LOSS_RUN, n=lo.n))
    if s.current and s.current[1] >= 2:
        won, n = s.current
        if won:
            lines.append(f"📈 Right now: won the last {n}. " + say(s, "now", NOW_WIN))
        else:
            lines.append(f"📉 Right now: lost the last {n}. " + say(s, "now", NOW_LOSS))
    best, worst = nights(s)
    if best or worst:
        lines.append("")
    if best:
        lines.append(f"🌙 Best night: {day(best.start)}, {best.rec}. " + say(s, "bnight", BEST_NIGHT))
    if worst:
        lines.append(f"⚰️ Worst night: {day(worst.start)}, {worst.rec}. " + say(s, "wnight", WORST_NIGHT))
    extra = [(icon, x) for icon, x in (("🧂", tilt(s)), ("🕓", late_insight(s)), ("🌃", daypart_insight(s))) if x]
    if extra:
        lines.append("")
        lines += [f"{icon} {x[1]}" for icon, x in extra]
    wd = weekday_line(s)
    if wd:
        lines.append(wd)
    lines += ["", prediction_line(s)]
    if not lines:
        lines.append(say(s, "nostreak", ["Not enough games for a streak. Play more. (Don't)"]))
    return lines


# -- rivalry ---------------------------------------------------------------------

NEVER_MET = [
    "Never on opposite teams in {days}. Too scared to find out who's actually better",
    "Zero games against each other. The rivalry lives entirely in the group chat",
    "No games against each other, so every 'I'm better than you' is still unproven. You both like it that way",
    "You've never queued into each other. Cowards, or friends. Hard to tell",
]
OWNS = [
    "{a} owns {b}. Bring it up at every opportunity",
    "{a} wins this one. {b} will say the teammates were the difference",
]
EVEN_RIVALRY = ["Dead even. The tiebreaker will be decided in voice chat, loudly"]


def rivalry_chapter(s: Story) -> list[str]:
    lines = []
    for a, b, r in s.rivalry:
        an, bn = escape(a.name), escape(b.name)
        if not r.n:
            lines.append(f"<b>{an}</b> vs <b>{bn}</b>: " + say(s, "riv" + a.name + b.name, NEVER_MET, days="6 months"))
            continue
        lines.append(f"<b>{an}</b> {r.w}–{r.l} <b>{bn}</b> (on opposite teams)")
        if r.w != r.l:
            win, lose = (an, bn) if r.w > r.l else (bn, an)
            lines.append("   " + say(s, "riv" + a.name + b.name, OWNS, a=win, b=lose))
        else:
            lines.append("   " + say(s, "riv" + a.name + b.name, EVEN_RIVALRY))
    return lines


# -- awards and player types --------------------------------------------------------

# (key, emoji, title, how to show the number, lowest wins?, only if the number passes this, generic lines)
AWARDS = [
    ("deaths", "💀", "Grey Screen Enthusiast", "{v:.1f} deaths a game", False, None,
     ["The respawn timer knows {name} by name", "More time dead than some people spend alive"]),
    ("kills", "🎬", "Main Character", "{v:.1f} kills a game", False, None,
     ["Everyone else is an extra in {name}'s movie", "Takes every last hit, including on heroes"]),
    ("assists", "🤝", "Professional Helper", "{v:.1f} assists a game", False, None,
     ["Always there, never the one who gets the kill", "Half of everyone's KDA belongs to {name}"]),
    ("gpm", "🌾", "Farmville", "{v:.0f} GPM", False, None,
     ["Every creep, every camp, every time", "The map is a farm and {name} is the farmer"]),
    ("dmg", "🔥", "Pyromaniac", "{v:.0f} hero damage a minute", False, None,
     ["Spells first, questions later", "Damage done, whether it mattered or not"]),
    ("td", "🏚", "Tower Allergy", "{v:.0f} tower damage a game as a core", True, lambda v: v < 2500,
     ["Towers are scary. Best not to touch them", "Hits heroes, avoids buildings. Winning is optional"]),
    ("heal", "💚", "Florence Nightingale", "{v:.0f} healing a game", False, lambda v: v >= 1500,
     ["Keeps everyone alive, mostly against their will", "The team's NHS"]),
    ("wards", "👁", "Golden Sentry", "{v:.1f} wards a game", False, lambda v: v >= 3,
     ["The only one who buys wards, and everyone knows it", "Lights up the map so the others can ignore it"]),
]  # fmt: skip
MVP_LINES = ["Every one of them screenshotted", "The trophy cabinet is getting full"]
SLEEP_GOOD = ["Sleep is for people with MMR to spare", "The ladder is softer at 3am, apparently"]
SLEEP_BAD = ["Still queueing at 3am. Still losing at 3am", "Nothing good happens after midnight, and {name} proves it nightly"]

# Personal award lines (Dota friend ID -> award key or "any" -> lines), on the same running jokes as roasts.PERSONAL
_MIC = {
    "gpm": ["All those small camps add up", "Cleared the small camp so often it counts as a job"],
    "td": ["Towers aren't small camps, so {name} isn't interested"],
    "kills": ["Took a break from the small camp to kill some heroes"],
    "any": ["Picked up on the way to the small camp"],
}
_GS = {
    "mvp": ["{n} MVPs, every one screenshotted for the group chat", "{name} is already framing these"],
    "any": ["Not an MVP, but {name} will screenshot it anyway", "Close enough to MVP for {name} to post it"],
}
_ANDREW = {
    "deaths": ["Normal heroes are hard. Go back to Ability Draft"],
    "any": ["Would've been better at it in Ability Draft", "Earned in normal Dota, somehow"],
}
_NICK = {
    "deaths": ["Built a bot to count deaths, then led the count"],
    "any": ["Awarded by the bot {name} built. Totally fair", "The bot's creator wins an award. Nothing to see here"],
}
_KAWCH = {
    "sleep": ["Up late grinding. Some of it was even Dota"],
    "gpm": ["Farms like it's a Maple grind"],
    "any": ["Earned between Maple sessions", "Imagine the numbers without Maple"],
}
PERSONAL_AWARDS = {
    55636689: _MIC,
    103826341: _GS,
    129229916: {**_GS, "name": "GS"},
    100648413: _ANDREW,
    55775392: _NICK,
    133695213: {**_NICK, "name": "Nick"},
    191871359: _KAWCH,
}


def award_line(s: Story, aid: int, key: str, generic: list[str], used: set, **v) -> str:
    """A personal line when there's one for this award; otherwise, once per friend, maybe a general personal one."""
    mine = PERSONAL_AWARDS.get(aid) or {}
    v["name"] = escape(mine.get("name", "")) or v.get("name", "")
    lines = mine.get(key)
    if not lines and mine.get("any") and aid not in used and zlib.crc32(f"{aid}{key}{s.record.n}".encode()) % 2 == 0:
        lines = mine["any"]
        used.add(aid)
    return say(s, "award" + key + str(aid), lines or generic, **v)


def awards(s: Story) -> list[str]:
    out, used = [], set()
    ids = {c.name: aid for aid, c in s.carries.items()}
    for key, emoji, title, fmt, lowest, ok, generic in AWARDS:
        rows = [(c, c.mean(key)) for c in s.carries.values() if c.mean(key) is not None]
        if len(rows) < 2:
            continue
        c, v = (min if lowest else max)(rows, key=lambda t: t[1])
        if ok and not ok(v):
            continue
        out.append(
            f"{emoji} <b>{title}</b>: {escape(c.name)}, {fmt.format(v=v)}. "
            + award_line(s, ids[c.name], key, generic, used, name=escape(c.name))
        )
    top = max(s.carries.values(), key=lambda c: c.mvp, default=None)
    if top and top.mvp >= 2:
        out.append(
            f"⭐ <b>Screenshot Collector</b>: {escape(top.name)}, {top.mvp} Dota MVPs. "
            + award_line(s, ids[top.name], "mvp", MVP_LINES, used, name=escape(top.name), n=top.mvp)
        )
    owl = max(s.profiles.items(), key=lambda t: t[1].midnight.n, default=None)
    if owl and owl[1].midnight.n >= 5:
        aid, p = owl
        r = p.midnight
        out.append(
            f"🦉 <b>Who Needs Sleep</b>: {escape(p.name)}, {r.n} games after midnight ({r}). "
            + award_line(s, aid, "sleep", SLEEP_GOOD if r.rate >= 0.5 else SLEEP_BAD, used, name=escape(p.name))
        )
    return out


# Habits (each friend's strongest one), from all of each friend's games in the period: (what it shows, lines)
TYPES = {
    "hostage": ("{share}% of games on {h1}, {h2} and {h3}",
                ["Found three heroes years ago and never left", "The draft is decided before the game starts"]),
    "tourist": ("{distinct} different heroes in {n} games",
                ["Visits every hero, masters none", "Random would be more consistent"]),
    "donor": ("{deaths:.1f} deaths a game",
              ["Gives generously to the enemy's gold", "First in line to die for the team, whether the team asked or not"]),
    "main": ("{kills:.1f} kills a game",
             ["Everyone else is the supporting cast", "The kill feed is a personal highlight reel"]),
    "enabler": ("{assists:.1f} assists a game",
                ["Makes everyone else look good", "Behind every kill is {name}, and nobody notices"]),
    "vampire": ("{night}% of games after midnight",
                ["Only comes out at night", "Sunlight is for people with jobs"]),
    "grinder": ("{per_session:.1f} games a night",
                ["'One more' means five", "Doesn't play sessions, works shifts"]),
    "scientist": ("{adp}% of games are Ability Draft",
                  ["Normal Dota is for normal people", "Why pick a hero when you can build one"]),
    "speedrunner": ("{turbop}% of games are Turbo",
                    ["Real Dota takes too long", "Has places to be. Not many, but some"]),
    "regular": ("nothing stands out", ["Perfectly average. Unsettling", "Hard to roast. Annoying"]),
}  # fmt: skip


def type_scores(p) -> dict[str, float]:
    """How strongly each type fits (1.0 = just over the line)."""
    picked = sum(p.heroes.values())
    out = {
        "donor": p.deaths / 7.5,
        "main": p.kills / 9,
        "enabler": p.assists / 16,
        "grinder": p.per_session / 4.5,
    }
    if picked >= 15:
        out["hostage"] = sum(n for _, n in p.top()) / picked / 0.45
        out["tourist"] = p.distinct / picked / 0.5
    if p.n >= 10:
        out["vampire"] = p.midnight.n / p.n / 0.25
        out["scientist"] = p.ad / p.n / 0.25
        out["speedrunner"] = p.turbo / p.n / 0.25
    return out


def player_types(s: Story) -> list[tuple[int, str]]:
    """[(friend id, type key)]: everyone a different type, as many real types as possible, best fits first.

    A type fits from 1.0; if someone's clear fits are all taken, a near miss (0.85+) beats "The Regular".
    """
    people = [aid for aid in (f.account_id for f in s.friends) if s.profiles[aid].n]
    options = {}
    for aid in people:
        scores = type_scores(s.profiles[aid])
        keep = 4 if len(people) <= 5 else 2  # the search is (keep + 1) ** people
        options[aid] = sorted(((v, k) for k, v in scores.items() if v >= 0.85), reverse=True)[:keep]

    best: tuple = ((-1, -1.0), [])

    def search(i: int, taken: frozenset, picked: list, typed: int, total: float) -> None:
        nonlocal best
        if i == len(people):
            if (typed, total) > best[0]:
                best = ((typed, total), list(picked))
            return
        aid = people[i]
        for v, k in options[aid]:
            if k not in taken:
                search(i + 1, taken | {k}, picked + [(aid, k)], typed + 1, total + min(v, 1.0) + (v >= 1.0))
        search(i + 1, taken, picked + [(aid, "regular")], typed, total)

    search(0, frozenset(), [], 0, 0.0)
    return best[1]


def type_line(s: Story, aid: int, key: str, heroes: dict[int, str]) -> str:
    p = s.profiles[aid]
    what, lines = TYPES[key]
    top = [hero(heroes, h) for h, _ in p.top()] + ["?"] * 3
    picked = sum(p.heroes.values()) or 1
    v = {
        "share": round(100 * sum(n for _, n in p.top()) / picked), "h1": top[0], "h2": top[1], "h3": top[2],
        "distinct": p.distinct, "n": picked, "deaths": p.deaths, "kills": p.kills, "assists": p.assists,
        "night": round(100 * p.midnight.n / p.n), "per_session": p.per_session,
        "adp": round(100 * p.ad / p.n), "turbop": round(100 * p.turbo / p.n), "name": escape(p.name),
    }  # fmt: skip
    return f"<b>{escape(p.name)}</b>: {what.format(**v)}. " + say(s, "type" + p.name, lines, name=escape(p.name))


def awards_chapter(s: Story, heroes: dict[int, str]) -> list[str]:
    lines = ["<b>Habits</b> <i>(all their games, 6 months)</i>"]
    lines += ["🧬 " + type_line(s, aid, key, heroes) for aid, key in player_types(s)]
    got = awards(s)
    lines += ["", f"<b>Awards</b> <i>(last {s.rated} games together)</i>"]
    lines += got or ["Not enough rated games together for awards yet."]
    return lines


# -- form and the prediction ----------------------------------------------------------

FORM_CROSS = [
    "Somewhere around {month}, {up} and {down} swapped places",
    "{up} is trending up, {down} is trending down. Someone's passing the torch, and it isn't on purpose",
]
FORM_UP = ["Getting better together. Slowly. Expensively", "Improving together. Don't look at the first three months"]
FORM_DOWN = ["Getting worse together. At least you're consistent about it", "The duo peaked in {month}. Sorry"]


def form_lines(s: Story) -> list[str]:
    month = f"{local(s.split_at):%B}"
    rows = [(p.name, p.form) for p in s.profiles.values() if p.form[0].n >= 5 and p.form[1].n >= 5]
    lines = []
    if rows:
        lines.append(f"📈 Form, before → since {month} (all games): " + " · ".join(f"{escape(n)} {a.pct}% → {b.pct}%" for n, (a, b) in rows))
    a, b = s.form
    if a.n >= 5 and b.n >= 5:
        lines.append(f"📈 Together: {a.pct}% → {b.pct}%")
    moves = {n: b.pct - a.pct for n, (a, b) in rows}
    if moves and max(moves.values()) >= 8 and min(moves.values()) <= -8:
        up, down = max(moves, key=moves.get), min(moves, key=moves.get)
        lines.append(say(s, "form", FORM_CROSS, month=month, up=escape(up), down=escape(down)))
    elif a.n >= 5 and b.n >= 5 and b.pct - a.pct >= 8:
        lines.append(say(s, "form", FORM_UP, month=month))
    elif a.n >= 5 and b.n >= 5 and a.pct - b.pct >= 8:
        lines.append(say(s, "form", FORM_DOWN, month=month))
    return lines


PREDICT_GOOD = ["The numbers say go", "Queue. Now. Before the model changes its mind", "Green light. Don't waste it"]
PREDICT_MEH = ["A coin flip with extra steps", "Could go either way. It usually goes the other way"]
PREDICT_BAD = ["The model suggests sleep", "Maybe watch a pro game instead", "The bot advises against it. The bot will be ignored"]
PREDICT_TILT = ["Two losses in already. The model suggests sleep", "Tilted and queueing. Bold"]


def prediction_line(s: Story) -> str:
    p = predict(s)
    when = p.when + (f", game {p.nth} of the night" if p.nth > 1 else "")
    lines = PREDICT_TILT if p.losses >= 2 else PREDICT_GOOD if p.pct >= 58 else PREDICT_MEH if p.pct >= 45 else PREDICT_BAD
    why = f" ({', '.join(p.reasons)})" if p.reasons else ""
    seed = s.names + [p.when, p.nth]
    return f"🔮 Queue now ({when}): <b>{p.pct}%</b>{why}. <i>{pick(lines, *seed)}</i>"


# -- cards ----------------------------------------------------------------------


def header(s: Story) -> list[str]:
    r = s.record
    return [
        f"📖 {names(s)} · last {DAYS // 30} months",
        f"{r.n} games together ({round(s.hours)} hours of your lives) · <b>{r}</b> ({r.pct}%)",
    ]


def too_few(s: Story) -> str:
    if not s.games:
        line = pick(
            [
                "Not a single game together in {days}. Is this even a friendship?",
                "Zero games together in {days}. You just talk about Dota, don't you",
            ],
            *s.names,
        ).format(days="6 months")
        return f"📖 {names(s)}\n\n{line}\n\n<i>Games count when you're all on the same team. Is Expose Public Match Data on for everyone?</i>"
    r = s.record
    return f"📖 {names(s)}\n\nOnly {r.n} game{'s' if r.n > 1 else ''} together in 6 months ({r}). Not enough for a story yet. Queue up."


def story(s: Story, heroes: dict[int, str]) -> str:
    """The front page: the record and the most telling line from each chapter."""
    if s.record.n < MIN_GAMES:
        return too_few(s)
    lines = header(s) + [record_line(s), ""]

    tv = together_verdict(s)
    if tv:
        apart = " · ".join(f"{escape(f.name)} {s.apart[f.account_id].pct}%" for f in s.friends if s.apart[f.account_id].n)
        lines.append(f"🤝 Apart: {apart}. {tv}")
    cv = carry_verdict(s)
    if cv:
        lines.append(f"🎒 {cv}")
    bp = best_pick(s)
    if bp:
        lines.append("🦸 " + say(s, "bp", BEST_PICK, name=escape(bp[0]), hero=hero(heroes, bp[1]), rec=str(bp[2])))
    na = never_again(s)
    if na:
        lines.append("🚫 " + say(s, "na", NEVER_AGAIN, name=escape(na[0]), hero=hero(heroes, na[1]), rec=str(na[2])))
    else:
        for f in s.friends:
            dl = drought_line(s, f.account_id, heroes)
            if dl:
                lines.append(f"🏜 {escape(f.name)}: {dl}")
                break
    worst, _ = nemesis_rows(s)
    if worst:
        h, r = worst[0]
        lines.append("😈 " + say(s, "nem", NEMESIS, hero=hero(heroes, h), rec=str(r), pct=r.pct))
    found = (length_insight(s), side_insight(s), tilt(s), late_insight(s), daypart_insight(s), *conditions(s)[:1])
    ins = [x for x in found if x and x[0] >= 1.0]
    if ins:
        lines.append("⚖️ " + max(ins, key=lambda x: x[0])[1])
    lo = s.loss_streak
    if lo.n >= 4:
        lines.append(f"🧊 Worst run: {lo.n} losses in a row ({span(lo.start, lo.end)}). " + say(s, "lrun", LOSS_RUN, n=lo.n))
    elif s.win_streak.n >= 4:
        w = s.win_streak
        lines.append(f"🔥 Best run: {w.n} wins in a row ({span(w.start, w.end)}). " + say(s, "wrun", WIN_RUN))
    lines.append(prediction_line(s))
    lines += ["", "<i>Tap a chapter for the full story.</i>"]
    return "\n".join(lines)


def chapter(s: Story, key: str, heroes: dict[int, str]) -> str:
    if s.record.n < MIN_GAMES:
        return too_few(s)
    title = dict(CHAPTERS).get(key, "")
    if key == "h":
        body = heroes_chapter(s, heroes)
    elif key == "n":
        body = nemesis_chapter(s, heroes)
    elif key == "w":
        body = winlose_chapter(s)
    elif key == "t":
        r = s.record
        body = [f"Together: <b>{r}</b> ({r.pct}%)"]
        ju = s.just_us
        apart = [f"{escape(f.name)} {s.apart[f.account_id]} ({s.apart[f.account_id].pct}%)" for f in s.friends if s.apart[f.account_id].n]
        if apart:
            body.append("Apart: " + " · ".join(apart))
        tv = together_verdict(s)
        if tv:
            body.append(tv)
        if s.plus:
            line = f"Just {you(len(s.friends))}: {ju} ({ju.pct}%)"
            if ju.n >= 8 and ju.pct <= r.pct - 8:
                line += " — " + say(s, "just", JUST_BAD)
            elif ju.n >= 8 and ju.pct >= r.pct + 8:
                line += " — " + say(s, "just", JUST_GOOD)
            body += ["", line]
            body += [plus_line(s, name, r) for name, r in sorted(s.plus.items(), key=lambda t: -t[1].n)]
        form = form_lines(s)
        if form:
            body += [""] + form
    elif key == "c":
        body = carries_chapter(s)
    elif key == "a":
        body = awards_chapter(s, heroes)
    elif key == "s":
        body = streaks_chapter(s)
    elif key == "r":
        body = rivalry_chapter(s)
    else:
        return story(s, heroes)
    return "\n".join([f"<b>{title}</b> · {names(s)}", ""] + body)


# -- pairs (/us with one name or none) --------------------------------------------

BEST_DUO = ["The squad's best duo. Queue together, always", "The partnership that actually works", "Certified duo. Frame it"]
WORST_DUO = [
    "Worst duo in the squad. Some friendships are better off-line",
    "Queue separately. For everyone's sake",
    "The partnership that shouldn't be",
]


def pairs_card(rows, focus: str | None = None) -> str:
    """rows: [(Friend, Friend, Rec)] with enough games, best first (see sort_pairs)."""
    if not rows:
        return "Not enough games together to compare. Is Expose Public Match Data on?"
    title = f"🤝 <b>{escape(focus)}'s duo partners</b>" if focus else "🤝 <b>Best and worst duos</b>"
    lines = [title + " · last 6 months, same team", ""]
    for a, b, r in rows:
        who = escape(b.name if focus and a.name == focus else a.name if focus else f"{a.name} + {b.name}")
        lines.append(f"{who}: {r} ({r.pct}%) · {r.n} games")
    if len(rows) >= 2:
        best, worst = rows[0], rows[-1]
        seed = [focus or "", len(rows), best[2].n]
        bn = escape(f"{best[0].name} + {best[1].name}")
        wn = escape(f"{worst[0].name} + {worst[1].name}")
        lines += ["", f"🏆 {bn}: <i>{pick(BEST_DUO, *seed)}</i>", f"🗑 {wn}: <i>{pick(WORST_DUO, *seed)}</i>"]
    lines += ["", "<i>Tap a pair for the full story, or try</i> <code>/us nick mic</code>"]
    return "\n".join(lines)


def sort_pairs(rows, min_games: int):
    """Pairs with enough games, best win rate first."""
    return sorted((t for t in rows if t[2].n >= min_games), key=lambda t: (-t[2].rate, -t[2].n))

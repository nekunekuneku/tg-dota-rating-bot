"""Telegram HTML formatting. Pure functions: rating in, (text) out.

Goal: the default card fits on one phone screen. Details live behind
buttons ("All players", "Why?") instead of being dumped up front.
"""

from __future__ import annotations

import time
from html import escape as _escape

from . import roasts
from .hero_stuns import NO_STUN_BELOW, STUNS_PER_MIN
from .scoring import COMPONENT_LABELS, MatchRating, PlayerRating

def escape(text: str) -> str:
    """Telegram HTML only needs <, > and & escaped; leave quotes readable."""
    return _escape(text, quote=False)


VERDICT_EMOJI = {
    "Carried": "🔥",
    "Tried hard": "🦸",
    "Good": "👍",
    "OK": "▫️",
    "Got carried": "🎒",
    "Weak": "👎",
    "Bad": "🫠",
    "Threw?": "💀",
}

GAME_MODES = {1: "All Pick", 2: "Captains Mode", 3: "Random Draft", 4: "Single Draft", 5: "All Random",
              16: "Captains Draft", 18: "Ability Draft", 22: "All Pick", 23: "Turbo"}  # fmt: skip
LOBBIES = {0: "Normal", 1: "Practice", 2: "Tournament", 7: "Ranked"}


def duration(sec: int) -> str:
    return f"{sec // 60}:{sec % 60:02d}"


OTHER_MODE_TAGS = {2: "CM", 3: "RD", 4: "SD", 5: "AR", 16: "CD"}


def mode_tag(m: MatchRating) -> str:
    """Short tag for lists: R ranked, N normal, T turbo, AD ability draft, CM, ..."""
    if m.game_mode == ABILITY_DRAFT:
        return "AD"
    if m.game_mode == 23:
        return "T"
    if m.lobby_type == 7:
        return "R"
    if m.game_mode in (1, 22):
        return "N"
    return OTHER_MODE_TAGS.get(m.game_mode, "?")


def mode_name(m: MatchRating) -> str:
    mode = GAME_MODES.get(m.game_mode, f"mode {m.game_mode}")
    lobby = LOBBIES.get(m.lobby_type)
    return f"{lobby} {mode}" if lobby and mode != "Turbo" else mode


def signed(x: float) -> str:
    x = round(x, 2) + 0.0  # turns -0.00 into +0.00
    return f"{x:+.2f}".replace("-", "−")


def short(name: str, n: int) -> str:
    return name if len(name) <= n else name[: n - 1] + "…"


def verdict_tag(r: PlayerRating) -> str:
    return f"{VERDICT_EMOJI.get(r.verdict, '')} {r.verdict}".strip()


def who(r: PlayerRating, heroes: dict[int, str], friends: dict[int, str]) -> str:
    """'Ruslan (Juggernaut)' for friends, just 'Juggernaut' for randoms."""
    hero = escape(heroes.get(r.hero_id, f"Hero #{r.hero_id}"))
    friend = friends.get(r.account_id) if r.account_id else None
    return f"<b>{escape(friend)}</b> ({hero})" if friend else hero


def header(m: MatchRating) -> str:
    side = "Radiant" if m.radiant_win else "Dire"
    return (
        f"🏆 <b>{side} victory</b> · {m.radiant_score}–{m.dire_score} · {duration(m.duration)}\n"
        f"{mode_name(m)} · <a href=\"https://www.opendota.com/matches/{m.match_id}\">#{m.match_id}</a>"
    )


ABILITY_DRAFT = 18


def drafted(r: PlayerRating, abilities: dict[int, str]) -> str:
    """'Thunder Clap · Vengeance Aura · Nether Swap · Gust' (talents already filtered out)."""
    return " · ".join(escape(abilities[a]) for a in r.abilities if a in abilities)


AWARD_NAMES = {"MVP": "MVP", "TOP_CORE": "Top Core", "TOP_SUPPORT": "Top Support"}


def joke_ctx(r: PlayerRating, heroes: dict[int, str], friends: dict[int, str], ability_draft: bool, **extra) -> dict:
    """What a joke may know about the player besides the stat itself."""
    ctx = dict(account_id=r.account_id, won=r.won, ad=ability_draft, **extra)
    if r.award in AWARD_NAMES:
        ctx["award"] = AWARD_NAMES[r.award]
    if heroes.get(r.hero_id):
        ctx["hero"] = heroes[r.hero_id]
    if friends.get(r.account_id):
        ctx["name"] = friends[r.account_id]
    return ctx


# Label for the worst friend on the team: (score under, icon, label).
# The first row the score is under wins; above all of them, no label.
WIN_TIERS = [(35, "🎒", "got carried"), (50, "🧳", "passenger"), (60, "🔗", "weakest link")]
LOSS_TIERS = [(30, "🗑", "griefer"), (42, "⚓", "anchor"), (50, "🔗", "weakest link")]


def tier(r: PlayerRating, tiers) -> tuple[str, str]:
    if not r.won and r.verdict == "Threw?":
        return "🗑", "griefer"
    for under, icon, tag in tiers:
        if r.score < under:
            return icon, tag
    return "👎", ""


def squad_lines(
    side: list[PlayerRating],
    won: bool,
    mvp_slot: int | None,
    heroes: dict[int, str],
    friends: dict[int, str],
    abilities: dict[int, str] | None = None,
    match_id: int = 0,
    ability_draft: bool = False,
    mvp_known: bool = False,
) -> list[str]:
    """Comments for the friends on one team.

    Win:  best friend = MVP (if they're the match MVP) or "best of us", with
          their best stat. Worst friend gets a label by how bad they were
          (see WIN_TIERS), plus their worst stat if they were below normal.
    Loss: everyone below normal shows their worst stat; the best friend, if
          above normal, shows their best stat. Worst friend gets a label from
          LOSS_TIERS - nobody is blamed for a loss they played well in.
    """
    side = sorted(side, key=lambda r: -r.score)
    best, worst = side[0], side[-1]
    solo = len(side) == 1
    notes: dict[int, tuple[str, str, object]] = {}  # slot -> (icon, tag, Component | None)

    def bad(r):  # worst stat, only for someone who was actually below normal
        return r.worst_stat() if r.ruin_meter < 0 else None

    meh: set[int] = set()  # played fine (50+): a light jab at their weakest stat instead

    if won:
        for r in side:
            notes[r.slot] = ("▫️", "", None)
        if not solo:
            icon, tag = tier(worst, WIN_TIERS)
            notes[worst.slot] = (icon, tag, bad(worst))
            if worst.ruin_meter >= 0:
                meh.add(worst.slot)
        good = best.best_stat()
        notes[best.slot] = (
            ("⭐", "MVP") if best.slot == mvp_slot else ("💪", "best of us")
        ) + ((good if good and good.score > 50 else None),)
        # Dota's own MVP can be a friend who isn't our top scorer: they still get the star.
        star = next((r for r in side if r.slot == mvp_slot), None)
        if star and star is not best:
            meh.discard(star.slot)
            star_stat = star.best_stat()
            notes[star.slot] = ("⭐", "MVP", star_stat if star_stat and star_stat.score > 50 else None)
    else:
        for r in side:
            notes[r.slot] = ("👎", "", bad(r))
            if r.ruin_meter >= 0:
                meh.add(r.slot)
        if best.ruin_meter > 0:
            meh.discard(best.slot)
            notes[best.slot] = ("👍", "best of us", best.best_stat())
        icon, tag = tier(worst, LOSS_TIERS)
        if tag and not (solo and tag == "weakest link"):
            notes[worst.slot] = (icon, tag, bad(worst))

    # Match stats first, one line per friend (plus drafted skills in Ability Draft)...
    lines = []
    for r in side:
        lines.append(
            f"{who(r, heroes, friends)} · pos {r.position} · {r.kda} · <b>{round(r.score)}</b> ({signed(r.ruin_meter)})"
        )
        skills = drafted(r, abilities) if abilities else ""
        if skills:
            lines.append(f"<blockquote>🎲 {skills}</blockquote>")
    # ...then the comments underneath.
    comments = []
    for r in side:
        icon, tag, stat = notes[r.slot]
        if r.slot in meh and r.worst_stat():
            icon = "🔸" if not tag else icon
            line = roasts.meh(r.worst_stat(), f"{match_id}:{r.slot}", joke_ctx(r, heroes, friends, ability_draft))
            name = escape(friends.get(r.account_id, "?"))
            head = f"{icon} <b>{tag[0].upper() + tag[1:]}</b>: {name}" if tag else f"{icon} {name}"
            comments.append(f"{head} — {escape(line)}")
            continue
        if not tag and not stat:
            continue
        name = escape(friends.get(r.account_id, "?"))
        text = f"{icon} <b>{tag[0].upper() + tag[1:]}</b>: {name}" if tag else f"{icon} {name}"
        if stat:
            good = tag in ("MVP", "best of us")
            ctx = joke_ctx(r, heroes, friends, ability_draft, mvp=tag == "MVP", mvp_known=mvp_known, tag=tag)
            text += f" — {escape(roasts.line(stat, good, f'{match_id}:{r.slot}', ctx))}"
        comments.append(text)
    if comments:
        lines += [""] + comments
    return lines


def summary(
    m: MatchRating, heroes: dict[int, str], friends: dict[int, str], abilities: dict[int, str] | None = None
) -> str:
    """abilities: pass OpenDota.ability_names() for Ability Draft games to list drafted skills."""
    if m.game_mode != ABILITY_DRAFT:
        abilities = None
    ours = [r for r in m.players if r.account_id and r.account_id in friends]
    mvp_slot = m.mvp.slot if m.mvp else None
    link = f"{mode_name(m)} · <a href=\"https://www.opendota.com/matches/{m.match_id}\">#{m.match_id}</a>"
    score = f"{m.radiant_score}–{m.dire_score} · {duration(m.duration)}"
    sides = {r.is_radiant for r in ours}

    if len(sides) == 1:
        we_radiant = ours[0].is_radiant
        won = ours[0].won
        team = "Radiant" if we_radiant else "Dire"
        lines = [f"{'✅ <b>We won</b>' if won else '❌ <b>We lost</b>'} as {team} · {score}", link, ""]
        lines += squad_lines(
            ours, won, mvp_slot, heroes, friends, abilities, m.match_id, m.game_mode == ABILITY_DRAFT, m.mvp_known
        )
    elif len(sides) == 2:
        lines = [f"⚔️ <b>Friends on both sides</b> · {score}", link]
        for radiant in (True, False):
            side = [r for r in ours if r.is_radiant == radiant]
            won = side[0].won
            lines += ["", f"<b>{'Radiant' if radiant else 'Dire'}</b> {'✅' if won else '❌'}"]
            lines += squad_lines(
                side, won, mvp_slot, heroes, friends, abilities, m.match_id, m.game_mode == ABILITY_DRAFT, m.mvp_known
            )
    else:
        # Nobody from the squad: plain summary of the match.
        lines = [header(m), ""]
        if m.mvp:
            lines.append(f"⭐ MVP: {who(m.mvp, heroes, friends)} — {round(m.mvp.score)}")
        if m.best_loser:
            lines.append(f"🛡 Best on losing side: {who(m.best_loser, heroes, friends)} — {round(m.best_loser.score)}")
        for r in m.threw[:2]:
            blame = f" · {round(r.blame * 100)}% of the blame" if r.blame else ""
            lines.append(f"💀 Threw?: {who(r, heroes, friends)} — {round(r.score)}{blame}")

    if not m.parsed:
        lines.append(
            "\n⚠️ <i>Replay not parsed yet, so roles and some stats may be wrong. "
            "Give it a few minutes, then tap 🔄 Refresh.</i>"
        )
    if m.source == "stratz":
        lines.append("\n🛟 <i>OpenDota is down, so this came from STRATZ. Scores may differ a little.</i>")
    return "\n".join(lines)


def all_players(m: MatchRating, heroes: dict[int, str], friends: dict[int, str]) -> str:
    """Two compact monospace tables, one per team."""
    lines = [header(m), ""]
    for radiant in (True, False):
        team = sorted((r for r in m.players if r.is_radiant == radiant), key=lambda r: r.position)
        won = team[0].won if team else False
        lines.append(f"<b>{'Radiant' if radiant else 'Dire'}</b> {'✅' if won else '❌'}")
        rows = []
        for r in team:
            hero = short(heroes.get(r.hero_id, f"#{r.hero_id}"), 11)
            mark = "▸" if r.account_id and r.account_id in friends else " "
            rows.append(f"{mark}{r.position} {hero:<11} {r.kda:>8} {round(r.score):>3} {VERDICT_EMOJI.get(r.verdict, '')}")
        lines.append("<pre>" + escape("\n".join(rows)) + "</pre>")
    lines.append("<i>▸ = friend · number = score (50 is normal)</i>")
    return "\n".join(lines)


ROAST_BELOW = 35  # in the breakdown, roast stats under this (only for below-normal players)


def why(m: MatchRating, r: PlayerRating, heroes: dict[int, str], friends: dict[int, str]) -> str:
    """Full breakdown of one player's score."""
    lines = [
        f"🔍 {who(r, heroes, friends)} · pos {r.position} · {r.kda} · {'won' if r.won else 'lost'}",
        f"Score <b>{round(r.score)}</b>/100 · {verdict_tag(r)} · ruin-meter {signed(r.ruin_meter)}",
        "",
    ]
    ctx = joke_ctx(
        r, heroes, friends, m.game_mode == ABILITY_DRAFT, mvp=m.mvp is not None and m.mvp.slot == r.slot, mvp_known=m.mvp_known
    )
    for c in sorted(r.components, key=lambda c: -c.weight):
        flag = " ⚠️" if c.key in r.failures else ""
        lines.append(f"<b>{escape(c.label)}</b> {round(c.score)} <i>(weight {c.weight}%)</i>{flag}")
        # A quote block keeps wrapped lines indented; leading spaces or tree
        # markers only indent the first line on a phone.
        body = escape(c.detail)
        if r.ruin_meter < 0 and c.score < ROAST_BELOW:
            body += f"\n😬 <i>{escape(roasts.line(c, False, f'{m.match_id}:{r.slot}', ctx))}</i>"
            ctx = {**ctx, "personal": False}  # a personal line at most once per breakdown
        lines.append(f"<blockquote>{body}</blockquote>")

    skipped = list(r.skipped)
    hero_norm = STUNS_PER_MIN.get(r.hero_id)
    if "impact" in skipped and m.parsed and hero_norm is not None and hero_norm < NO_STUN_BELOW:
        skipped.remove("impact")
        hero = escape(heroes.get(r.hero_id, "this hero"))
        lines.append(f"\n<i>Stuns not counted: {hero} doesn't really stun. Weights rescaled.</i>")
    if skipped:
        names = ", ".join(escape(COMPONENT_LABELS[k]) for k in skipped)
        lines.append(f"\n<i>Not counted (no data yet): {names}. Weights rescaled.</i>")

    pos_note = "from lanes in the replay" if r.position_source == "lanes" else "guessed from last hits (no replay yet)"
    lines.append(f"<i>Position {pos_note}.</i>")

    if r.verdict == "Threw?":
        lines.append(
            f"<i>“Threw?” = lost, score under 30 and {len(r.failures)} clear failures (⚠️ = component under 20).</i>"
        )
    elif not r.won and r.blame is not None:
        lines.append(f"<i>Share of the loss: {round(r.blame * 100)}%.</i>")
    return "\n".join(lines)


def scoring_help() -> str:
    return (
        "<b>How scores work</b>\n"
        "Each player gets 0–100. <b>50 = normal for that hero in that position.</b> "
        "Ruin-meter is the same thing on a −1…+1 scale.\n\n"
        "Score = weighted average of:\n"
        "• <b>Farm</b> – GPM/XPM/LH vs. other games on that hero\n"
        "• <b>Hero damage</b> – vs. other games on that hero\n"
        "• <b>Kill participation</b> – vs. normal for the position\n"
        "• <b>Deaths</b> per 10 min – vs. normal for the position\n"
        "• <b>Buildings</b> – tower damage vs. that hero\n"
        "• <b>Stuns & healing</b> – stuns need a parsed replay\n"
        "• <b>Vision</b> – wards + dewards, parsed replay only\n\n"
        "<pre>"
        "     farm dmg kp  dth bld imp vis\n"
        "pos1  30  20  10  20  15   5   0\n"
        "pos2  25  25  15  20  10   5   0\n"
        "pos3  15  15  20  20  10  20   0\n"
        "pos4   5  15  25  15   5  20  15\n"
        "pos5   0  10  25  15   5  20  25"
        "</pre>\n"
        "<b>Threw?</b> only if you lost, scored under 30 <i>and</i> had 2+ components under 20. "
        "A bad KDA alone isn't enough.\n"
        "Tap <b>Why?</b> on any match to see the exact numbers."
    )


def profile(name: str, ratings: list[tuple[MatchRating, PlayerRating]], heroes: dict[int, str]) -> str:
    if not ratings:
        return f"<b>{escape(name)}</b>\nNo recent matches found."
    n = len(ratings)
    wins = sum(1 for _, r in ratings if r.won)
    avg = sum(r.score for _, r in ratings) / n
    meter = (avg - 50) / 50
    best_m, best = max(ratings, key=lambda t: t[1].score)
    worst_m, worst = min(ratings, key=lambda t: t[1].score)
    # newest on the right, like a chart
    strip = "".join("🟩" if r.score >= 60 else "🟥" if r.score < 40 else "⬜" for _, r in reversed(ratings))

    lines = [
        f"<b>{escape(name)}</b> · last {n} games",
        f"Ruin-meter <b>{signed(meter)}</b> · avg score {round(avg)} · {wins}–{n - wins}",
        strip,
        "",
        f"Best: {escape(heroes.get(best.hero_id, '?'))} {best.kda} — {round(best.score)} {verdict_tag(best)} "
        f"(<code>{best_m.match_id}</code>)",
        f"Worst: {escape(heroes.get(worst.hero_id, '?'))} {worst.kda} — {round(worst.score)} {verdict_tag(worst)} "
        f"(<code>{worst_m.match_id}</code>)",
    ]
    by_hero: dict[int, list[PlayerRating]] = {}
    for _, r in ratings:
        by_hero.setdefault(r.hero_id, []).append(r)
    top = sorted(by_hero.items(), key=lambda kv: (-len(kv[1]), -sum(x.score for x in kv[1])))[:3]
    if top:
        parts = []
        for hid, rs in top:
            w = sum(1 for x in rs if x.won)
            parts.append(f"{escape(heroes.get(hid, '?'))} {w}–{len(rs) - w} ({round(sum(x.score for x in rs) / len(rs))})")
        lines.append("Heroes: " + " · ".join(parts))
    lines.append("<i>🟩 60+ · ⬜ 40–60 · 🟥 under 40, newest on the right</i>")
    return "\n".join(lines)


def highlights(rows: list[dict]) -> tuple[tuple | None, tuple | None]:
    """(game of the period, shame of the period) as (name, MatchRating, PlayerRating)."""
    every = [(r["name"], m, p) for r in rows for m, p in r["games"]]
    if not every:
        return None, None
    return max(every, key=lambda x: x[2].score), min(every, key=lambda x: x[2].score)


def match_link(m: MatchRating) -> str:
    return f'<a href="https://www.opendota.com/matches/{m.match_id}">#{m.match_id}</a>'


def week(rows: list[dict], heroes: dict[int, str], days: int) -> str:
    """rows: [{name, games:[(MatchRating, PlayerRating)]}] for friends with games."""
    rows = [r for r in rows if r["games"]]
    if not rows:
        return f"Nobody played in the last {days} days. Is Expose Public Match Data on?"
    period = "week" if days <= 7 else "month"

    table = []
    for r in rows:
        games = r["games"]
        n = len(games)
        w = sum(1 for _, p in games if p.won)
        avg = sum(p.score for _, p in games) / n
        table.append({"name": r["name"], "n": n, "w": w, "avg": avg, "games": games})
    table.sort(key=lambda t: -t["avg"])

    match_ids = {m.match_id for t in table for m, _ in t["games"]}
    wins = {m.match_id for t in table for m, p in t["games"] if p.won}
    lines = [
        f"📅 <b>Last {days} days</b> · {len(match_ids)} matches · {len(wins)} won",
        "",
    ]
    rank_icons = ["🥇", "🥈", "🥉"]
    for i, t in enumerate(table):
        icon = rank_icons[i] if i < 3 else f"{i + 1}."
        meter = signed((t["avg"] - 50) / 50)
        lines.append(f"{icon} <b>{escape(t['name'])}</b> {meter} · {t['w']}–{t['n'] - t['w']}")

    eligible = [t for t in table if t["n"] >= 2] or table
    if len(eligible) >= 2:
        lines.append("")
        lines.append(f"🔥 Carry of the {period}: <b>{escape(eligible[0]['name'])}</b>")
        lines.append(f"💀 Ruiner of the {period}: <b>{escape(eligible[-1]['name'])}</b>")

    best, worst = highlights(table)
    for icon, label, hit in (("🏆", "Game", best), ("🤡", "Shame", worst)):
        if hit:
            name, m, p = hit
            lines.append(
                f"{icon} {label} of the {period}: {escape(name)} · {escape(heroes.get(p.hero_id, '?'))} "
                f"{p.kda} — {round(p.score)} · {match_link(m)}"
            )
    return "\n".join(lines)


def ago(ts: int, now: float | None = None) -> str:
    sec = max(0, int((now or time.time()) - ts))
    if sec < 3600:
        return f"{max(1, sec // 60)}m ago"
    if sec < 86400:
        return f"{sec // 3600}h ago"
    days = sec // 86400
    return "yesterday" if days == 1 else f"{days}d ago"


def history(name: str, games: list[tuple[MatchRating, PlayerRating]], heroes: dict[int, str]) -> str:
    """One line per game. Numbered so the buttons below can open each one."""
    if not games:
        return f"<b>{escape(name)}</b>\nNo recent matches found. Is Expose Public Match Data on?"
    n = len(games)
    wins = sum(1 for _, r in games if r.won)
    avg = sum(r.score for _, r in games) / n
    lines = [f"📜 <b>{escape(name)}</b> · last {n} games · {wins}–{n - wins} · avg {round(avg)}", ""]
    for i, (m, r) in enumerate(games, 1):
        hero = escape(heroes.get(r.hero_id, f"Hero #{r.hero_id}"))
        hero += f" ({mode_tag(m)})"
        lines.append(
            f"{i}. {'✅' if r.won else '❌'} {hero} {r.kda} · <b>{round(r.score)}</b> {verdict_tag(r)} · {ago(m.start_time)}"
        )
    return "\n".join(lines)


def our_history(items: list, heroes: dict[int, str], friends: dict[int, str], title: str, named: list[int] | None = None) -> str:
    """items: [(GroupMatch, MatchRating | None)]. One block per match. named: the summary is about just them."""
    if not items:
        return "No games with 2+ of you together in the last 6 months."
    lines = [f"👥 <b>{title}</b>", ""]
    for i, (g, m) in enumerate(items, 1):
        if m is None:
            names = ", ".join(escape(f.name) for f in g.friends)
            lines.append(f"{i}. ⏳ {names} · {ago(g.start_time)} · not on OpenDota yet")
            continue
        ours = [r for r in m.players if r.account_id in friends]
        sides = {r.won for r in ours}
        result = "⚔️" if len(sides) > 1 else ("✅" if ours and ours[0].won else "❌")
        lines.append(f"{i}. {result} {duration(m.duration)} · {ago(m.start_time)} · {mode_tag(m)}")
        parts = [f"{escape(friends[r.account_id])} {round(r.score)}{VERDICT_EMOJI.get(r.verdict, '')}" for r in sorted(ours, key=lambda r: -r.score)]
        lines.append("    " + " · ".join(parts))
    who = {a: friends[a] for a in named} if named else friends
    return "\n".join(lines + squad_summary([m for _, m in items if m], who))


def squad_summary(matches: list, friends: dict[int, str]) -> list[str]:
    """Footer for a list of games together: everyone's average and who topped the squad most."""
    if len(matches) < 3:
        return []
    scores: dict[int, list[float]] = {}
    top: dict[int, int] = {}
    for m in matches:
        ours = sorted((r for r in m.players if r.account_id in friends), key=lambda r: -r.score)
        for r in ours:
            scores.setdefault(r.account_id, []).append(r.score)
        if len(ours) > 1 and round(ours[0].score) == round(ours[1].score):
            continue  # a tie for top counts for nobody
        if ours:
            top[ours[0].account_id] = top.get(ours[0].account_id, 0) + 1
    people = sorted(scores, key=lambda a: -sum(scores[a]) / len(scores[a]))
    lines = ["", f"📊 <b>Across these {len(matches)}</b>"]
    for a in people:
        n = len(scores[a])
        games = "" if n == len(matches) else f" · {n} game{'s' if n != 1 else ''}"
        best = f" · top scorer {top.get(a, 0)}×" if len(people) > 2 else ""  # with two, the 🆚 line says it
        lines.append(f"{escape(friends[a])}: avg <b>{round(sum(scores[a]) / n)}</b>{best}{games}")
    both = [a for a in people if len(scores[a]) == len(matches)]
    if len(both) == 2:  # the same two in every game: say it as a head-to-head
        x, y = (round(s) for s in scores[both[0]]), (round(s) for s in scores[both[1]])
        pairs = list(zip(x, y))
        wins = {both[0]: sum(p > q for p, q in pairs), both[1]: sum(q > p for p, q in pairs)}
        a, b = sorted(both, key=lambda k: -wins[k])
        even = len(pairs) - wins[a] - wins[b]
        tie = f" ({even} tie{'s' if even > 1 else ''})" if even else ""
        lines.append(f"🆚 {escape(friends[a])} outscored {escape(friends[b])} in {wins[a]} of {len(pairs)}{tie}")
    return lines

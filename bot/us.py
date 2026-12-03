"""/us: what happens when these friends queue together (last 6 months).

Data:
- each friend's match list for the period (one OpenDota call per friend,
  only the fields we need), joined on match ID. A game counts when every named
  friend played on the same side. Others may have been there too.
- the enemy heroes in those games (OpenDota's /players/{id}/heroes with
  the other friends as included_account_id).
- the newest RATE_MAX games together are rated like any match card, for
  "who carries who" and throws/comebacks.

Everything here is pure analysis on plain data. The words are in us_text.py.
"""

from __future__ import annotations

import asyncio
import itertools
import math
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from .opendota import OpenDota, OpenDotaError
from .scoring import rate_match
from .service import Friend

DAYS = 180
RATE_MAX = 30  # newest games together that get fully rated (who carries who)
SESSION_GAP = 3 * 3600  # games closer than this are the same night
MEMO_FOR = 10 * 60
THROW_LEAD = 8000  # lost after leading by this much (gold) = threw it

TZ = ZoneInfo(os.getenv("BOT_TZ", "Asia/Singapore"))

REAL_MODES = {1, 2, 3, 4, 5, 16, 18, 22, 23}  # AP, CM, RD, SD, AR, CD, AD, ranked AP, turbo
SKIP_LOBBIES = {1, 4}  # practice lobbies, bots
ABILITY_DRAFT = 18
MIN_DURATION = 8 * 60  # remakes

DURATIONS = [(25, "under 25 min"), (35, "25–35 min"), (45, "35–45 min"), (10**6, "45+ min")]
DAYPARTS = [(6, "after midnight"), (12, "in the morning"), (18, "in the afternoon"), (24, "in the evening")]
WEEKDAYS = ["Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays", "Sundays"]


class Rec:
    """A win–loss record."""

    __slots__ = ("w", "l")

    def __init__(self, w: int = 0, l: int = 0):  # noqa: E741
        self.w, self.l = w, l

    def add(self, won: bool) -> None:
        if won:
            self.w += 1
        else:
            self.l += 1

    @property
    def n(self) -> int:
        return self.w + self.l

    @property
    def pct(self) -> int:
        return round(100 * self.w / self.n) if self.n else 0

    @property
    def rate(self) -> float:
        return self.w / self.n if self.n else 0.0

    def z(self, base: float) -> float:
        """How surprising this record is next to a base win rate (bigger = more of a story)."""
        return (self.rate - base) * math.sqrt(self.n)

    def __str__(self) -> str:
        return f"{self.w}–{self.l}"

    def __repr__(self) -> str:
        return f"Rec({self.w}, {self.l})"


@dataclass
class Game:
    match_id: int
    start: int
    duration: int
    won: bool
    radiant: bool
    mode: int
    heroes: dict[int, int]  # account -> hero
    deaths: dict[int, int]
    kills: dict[int, int]
    extra: list[int]  # other friends from the list on our side


@dataclass
class Streak:
    n: int = 0
    start: int = 0
    end: int = 0


@dataclass
class Session:
    start: int
    rec: Rec


@dataclass
class Carry:
    """One friend over the rated games."""

    name: str
    scores: list[float] = field(default_factory=list)
    win_scores: list[float] = field(default_factory=list)
    loss_scores: list[float] = field(default_factory=list)
    top: int = 0  # best of the named friends
    bottom: int = 0  # worst of the named friends
    mvp: int = 0
    threw: int = 0  # "Threw?" verdict
    carried: int = 0  # "Got carried" verdict
    good: Rec = field(default_factory=Rec)  # games where they scored 60+
    bad: Rec = field(default_factory=Rec)  # games where they scored under 40

    @property
    def avg(self) -> float:
        return sum(self.scores) / len(self.scores) if self.scores else 0.0


@dataclass
class Story:
    friends: list[Friend]
    games: list[Game]  # newest first
    record: Rec
    hours: float
    apart: dict[int, Rec]  # each friend without the other named ones
    plus: dict[str, Rec]  # when another friend from the list joins (by name)
    just_us: Rec  # no other friend from the list
    heroes: dict[int, dict[int, Rec]]  # account -> hero -> record (no Ability Draft)
    combos: dict[tuple[int, ...], Rec]  # hero per named friend -> record (no Ability Draft)
    nemesis: list[tuple[int, Rec]]  # enemy hero -> our record against it
    durations: list[tuple[str, Rec]]
    sides: dict[str, Rec]
    deaths: dict[str, float]  # average deaths between the named friends, in wins / losses
    feeders: dict[int, tuple[float, float]]  # account -> (avg deaths in wins, in losses)
    win_streak: Streak
    loss_streak: Streak
    current: tuple[bool, int] | None  # (won?, length) of the streak going on now
    sessions: list[Session]
    after_two_losses: Rec  # next game the same night after 2+ losses in a row
    after_win: Rec
    late: Rec  # game 4+ of a night
    early: Rec  # games 1-3
    weekdays: list[tuple[str, Rec]]
    dayparts: list[tuple[str, Rec]]
    rivalry: list[tuple[Friend, Friend, Rec]]  # (a, b, a's record against b)
    carries: dict[int, Carry]
    rated: int
    rated_wins: int
    throws: list[tuple[int, int]]  # (match id, biggest lead in gold) for games lost from far ahead
    comebacks: list[tuple[int, int]]  # (match id, biggest deficit)
    gold_games: int  # rated games with a gold graph (parsed)

    @property
    def names(self) -> list[str]:
        return [f.name for f in self.friends]

    @property
    def base(self) -> float:
        return self.record.rate


# -- data ----------------------------------------------------------------------


def counts(row: dict) -> bool:
    """A real game: a normal mode, not a bot or practice lobby, not a remake."""
    return (
        row.get("radiant_win") is not None
        and row.get("game_mode") in REAL_MODES
        and row.get("lobby_type") not in SKIP_LOBBIES
        and (row.get("duration") or 0) >= MIN_DURATION
    )


def radiant(row: dict) -> bool:
    return (row.get("player_slot") or 0) < 128


async def gather_lists(od: OpenDota, roster: list[Friend]) -> dict[int, list[dict]]:
    """Every friend's match list for the period. Friends whose list fails are left out."""
    lists = await asyncio.gather(*(od.history(f.account_id, DAYS) for f in roster), return_exceptions=True)
    if lists and all(isinstance(x, BaseException) for x in lists):
        raise OpenDotaError("OpenDota is not responding, try again in a minute")
    return {f.account_id: x for f, x in zip(roster, lists) if isinstance(x, list)}


def index(lists: dict[int, list[dict]]) -> dict[int, dict[int, dict]]:
    return {aid: {r["match_id"]: r for r in rows if counts(r)} for aid, rows in lists.items()}


def together(named: list[Friend], roster: list[Friend], by: dict[int, dict[int, dict]]) -> list[Game]:
    """Games where every named friend played on the same side, newest first."""
    first = by.get(named[0].account_id, {})
    others = [f for f in roster if f not in named]
    games = []
    for mid, r in first.items():
        rows = [by.get(f.account_id, {}).get(mid) for f in named]
        if any(x is None for x in rows):
            continue
        sides = {radiant(x) for x in rows}
        if len(sides) > 1:
            continue
        side = sides.pop()
        extra = [f.account_id for f in others if mid in by.get(f.account_id, {}) and radiant(by[f.account_id][mid]) == side]
        games.append(
            Game(
                match_id=mid,
                start=r.get("start_time") or 0,
                duration=r.get("duration") or 0,
                won=r["radiant_win"] == side,
                radiant=side,
                mode=r.get("game_mode") or 0,
                heroes={f.account_id: x.get("hero_id") or 0 for f, x in zip(named, rows)},
                deaths={f.account_id: x.get("deaths") or 0 for f, x in zip(named, rows)},
                kills={f.account_id: x.get("kills") or 0 for f, x in zip(named, rows)},
                extra=extra,
            )
        )
    games.sort(key=lambda g: -g.start)
    return games


def pair_records(roster: list[Friend], by: dict[int, dict[int, dict]]) -> list[tuple[Friend, Friend, Rec]]:
    """Every pair of friends and their record on the same side, most games first."""
    out = []
    for a, b in itertools.combinations(roster, 2):
        ra, rb = by.get(a.account_id, {}), by.get(b.account_id, {})
        rec = Rec()
        for mid in ra.keys() & rb.keys():
            if radiant(ra[mid]) == radiant(rb[mid]):
                rec.add(ra[mid]["radiant_win"] == radiant(ra[mid]))
        if rec.n:
            out.append((a, b, rec))
    out.sort(key=lambda t: -t[2].n)
    return out


def local(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, TZ)


# -- analysis ------------------------------------------------------------------


def analyze(named: list[Friend], roster: list[Friend], by: dict[int, dict[int, dict]], games: list[Game]) -> Story:
    ids = [f.account_id for f in named]
    record = Rec()
    for g in games:
        record.add(g.won)

    # Apart: each friend's games with none of the other named friends in them (either side)
    apart = {}
    for f in named:
        rec = Rec()
        for mid, r in by.get(f.account_id, {}).items():
            if not any(mid in by.get(o, {}) for o in ids if o != f.account_id):
                rec.add(r["radiant_win"] == radiant(r))
        apart[f.account_id] = rec

    name_of = {f.account_id: f.name for f in roster}
    plus: dict[str, Rec] = {}
    just_us = Rec()
    for g in games:
        for aid in g.extra:
            plus.setdefault(name_of[aid], Rec()).add(g.won)
        if not g.extra:
            just_us.add(g.won)

    heroes: dict[int, dict[int, Rec]] = {aid: {} for aid in ids}
    combos: dict[tuple[int, ...], Rec] = {}
    for g in games:
        if g.mode == ABILITY_DRAFT:
            continue  # random heroes, nobody picked them
        for aid in ids:
            heroes[aid].setdefault(g.heroes[aid], Rec()).add(g.won)
        combos.setdefault(tuple(g.heroes[aid] for aid in ids), Rec()).add(g.won)

    durations = [(label, Rec()) for _, label in DURATIONS]
    sides = {"Radiant": Rec(), "Dire": Rec()}
    dsum = {"wins": [], "losses": []}
    per: dict[int, tuple[list, list]] = {aid: ([], []) for aid in ids}
    for g in games:
        mins = g.duration / 60
        for i, (limit, _) in enumerate(DURATIONS):
            if mins < limit:
                durations[i][1].add(g.won)
                break
        sides["Radiant" if g.radiant else "Dire"].add(g.won)
        dsum["wins" if g.won else "losses"].append(sum(g.deaths.values()))
        for aid in ids:
            per[aid][0 if g.won else 1].append(g.deaths[aid])
    avg = lambda xs: sum(xs) / len(xs) if xs else 0.0  # noqa: E731
    deaths = {k: avg(v) for k, v in dsum.items()}
    feeders = {aid: (avg(w), avg(lo)) for aid, (w, lo) in per.items()}

    # Streaks and nights, oldest first
    chrono = sorted(games, key=lambda g: g.start)
    win_streak, loss_streak = Streak(), Streak()
    run = Streak()
    run_won = None
    for g in chrono:
        if g.won == run_won:
            run.n += 1
            run.end = g.start
        else:
            run, run_won = Streak(1, g.start, g.start), g.won
        best = win_streak if g.won else loss_streak
        if run.n > best.n:
            best.n, best.start, best.end = run.n, run.start, run.end
    current = (run_won, run.n) if chrono else None

    sessions: list[Session] = []
    after_two, after_win, late, early = Rec(), Rec(), Rec(), Rec()
    prev = None
    nth = 0
    losses_in_row = 0
    for g in chrono:
        new_night = prev is None or g.start - (prev.start + prev.duration) > SESSION_GAP
        if new_night:
            sessions.append(Session(g.start, Rec()))
            nth, losses_in_row = 0, 0
        else:
            if losses_in_row >= 2:
                after_two.add(g.won)
            if prev.won:
                after_win.add(g.won)
        nth += 1
        (late if nth >= 4 else early).add(g.won)
        sessions[-1].rec.add(g.won)
        losses_in_row = 0 if g.won else losses_in_row + 1
        prev = g

    weekdays = [(name, Rec()) for name in WEEKDAYS]
    dayparts = [(label, Rec()) for _, label in DAYPARTS]
    for g in games:
        t = local(g.start)
        weekdays[t.weekday()][1].add(g.won)
        for i, (limit, _) in enumerate(DAYPARTS):
            if t.hour < limit:
                dayparts[i][1].add(g.won)
                break

    rivalry = []
    for a, b in itertools.combinations(named, 2):
        ra, rb = by.get(a.account_id, {}), by.get(b.account_id, {})
        rec = Rec()
        for mid in ra.keys() & rb.keys():
            if radiant(ra[mid]) != radiant(rb[mid]):
                rec.add(ra[mid]["radiant_win"] == radiant(ra[mid]))
        rivalry.append((a, b, rec))

    return Story(
        friends=named,
        games=games,
        record=record,
        hours=sum(g.duration for g in games) / 3600,
        apart=apart,
        plus=plus,
        just_us=just_us,
        heroes=heroes,
        combos=combos,
        nemesis=[],
        durations=durations,
        sides=sides,
        deaths=deaths,
        feeders=feeders,
        win_streak=win_streak,
        loss_streak=loss_streak,
        current=current,
        sessions=sessions,
        after_two_losses=after_two,
        after_win=after_win,
        late=late,
        early=early,
        weekdays=weekdays,
        dayparts=dayparts,
        rivalry=rivalry,
        carries={f.account_id: Carry(f.name) for f in named},
        rated=0,
        rated_wins=0,
        throws=[],
        comebacks=[],
        gold_games=0,
    )


def add_ratings(story: Story, matches: list[dict]) -> None:
    """Who carries who, from fully rated games (the raw OpenDota matches)."""
    ids = [f.account_id for f in story.friends]
    side_of = {g.match_id: g.radiant for g in story.games}
    for raw in matches:
        try:
            m = rate_match(raw)
        except Exception:  # noqa: BLE001 - one odd match shouldn't sink the story
            continue
        ours = [p for p in (m.player_by_account(aid) for aid in ids) if p]
        if len(ours) != len(ids):
            continue
        story.rated += 1
        won = ours[0].won
        story.rated_wins += won
        top = max(ours, key=lambda p: p.score)
        bottom = min(ours, key=lambda p: p.score)
        for p in ours:
            c = story.carries[p.account_id]
            c.scores.append(p.score)
            (c.win_scores if won else c.loss_scores).append(p.score)
            c.top += p is top
            c.bottom += p is bottom
            c.mvp += bool(m.mvp and m.mvp.slot == p.slot)
            c.threw += p.verdict == "Threw?"
            c.carried += p.verdict == "Got carried"
            if p.score >= 60:
                c.good.add(won)
            elif p.score < 40:
                c.bad.add(won)
        adv = raw.get("radiant_gold_adv")
        if adv and m.match_id in side_of:
            story.gold_games += 1
            ours_adv = [a if side_of[m.match_id] else -a for a in adv]
            if not won and max(ours_adv) >= THROW_LEAD:
                story.throws.append((m.match_id, max(ours_adv)))
            if won and min(ours_adv) <= -THROW_LEAD:
                story.comebacks.append((m.match_id, -min(ours_adv)))
    story.throws.sort(key=lambda t: -t[1])
    story.comebacks.sort(key=lambda t: -t[1])


# -- putting it together -------------------------------------------------------

_memo: dict[tuple[int, ...], tuple[float, Story]] = {}


async def build(od: OpenDota, named: list[Friend], roster: list[Friend], progress=None) -> Story:
    """The whole story for these friends. Memoized briefly so chapter buttons are instant."""
    key = tuple(f.account_id for f in named)
    hit = _memo.get(key)
    if hit and time.monotonic() - hit[0] < MEMO_FOR:
        return hit[1]
    people = roster + [f for f in named if f not in roster]
    by = index(await gather_lists(od, people))
    games = together(named, people, by)
    story = analyze(named, people, by, games)
    if games:
        try:
            rows = await od.hero_matchups(named[0].account_id, [f.account_id for f in named[1:]], DAYS)
        except OpenDotaError:
            rows = []
        story.nemesis = [
            (r["hero_id"], Rec(r.get("against_win") or 0, (r.get("against_games") or 0) - (r.get("against_win") or 0)))
            for r in rows
            if r.get("against_games")
        ]
        newest = [g.match_id for g in games[:RATE_MAX]]
        done = 0

        async def one(mid: int) -> dict | None:
            nonlocal done
            try:
                return await od.match(mid)
            except OpenDotaError:
                return None
            finally:
                done += 1
                if progress:
                    await progress(done, len(newest))

        matches = [m for m in await asyncio.gather(*(one(mid) for mid in newest)) if m]
        add_ratings(story, matches)
    _memo[key] = (time.monotonic(), story)
    return story


async def pairs(od: OpenDota, roster: list[Friend]) -> list[tuple[Friend, Friend, Rec]]:
    """Every pair's record together over the period (for /us without names)."""
    return pair_records(roster, index(await gather_lists(od, roster)))

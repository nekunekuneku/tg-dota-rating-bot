"""Glue between OpenDota, the friend list and the scorer."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from .db import DB
from .modes import is_real_game
from .opendota import OpenDota, OpenDotaError
from .scoring import MatchRating, PlayerRating, rate_match

STEAM64_BASE = 76561197960265728
REFRESH_EVERY = 5 * 60
HISTORY_DAYS = 180  # how far back the group views look when the recent 20 aren't enough (same as /us)

ProgressFn = Callable[[int, int], Awaitable[None]]


@dataclass(frozen=True)
class Friend:
    account_id: int
    name: str


def load_roster(path: str | Path) -> list[Friend]:
    """friends.json: [{"id": 55775392, "name": "Nick"}, ...]"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [Friend(int(f["id"]), str(f["name"])) for f in data]


def find_friend(roster: list[Friend], query: str) -> Friend | list[Friend] | None:
    """Exact name, then unique prefix, then unique substring. A list means ambiguous."""
    q = query.strip().lstrip("@").lower()
    if not q:
        return None
    if q.isdigit():
        for f in roster:
            if f.account_id == int(q):
                return f
    for match in (
        lambda n: n == q,
        lambda n: n.startswith(q),
        lambda n: q in n,
    ):
        hits = [f for f in roster if match(f.name.lower())]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            return hits
    return None


def find_friends(roster: list[Friend], text: str) -> list[Friend] | str:
    """Several names, e.g. 'nick andrew', 'gs smurf, mic', 'nick and qg'.

    Names can have spaces, so the longest run of words that is exactly a
    name wins ('gs smurf' is GS Smurf, 'gs' alone is GS); otherwise each word
    is matched loosely like a single name. Returns the friends, or an error.
    """
    words = [w for w in re.split(r"[\s,&+]+", text.lower().replace("@", "")) if w and w != "and"]
    by_name = {f.name.lower(): f for f in roster}
    out: list[Friend] = []
    i = 0
    while i < len(words):
        for j in range(len(words), i, -1):
            f = by_name.get(" ".join(words[i:j]))
            if f:
                i = j
                break
        else:
            hit = find_friend(roster, words[i])
            if isinstance(hit, list):
                return f"“{words[i]}” could be " + " or ".join(h.name for h in hit) + "."
            if hit is None:
                return f"No one called “{words[i]}” on the list."
            f = hit
            i += 1
        if f not in out:
            out.append(f)
    return out


def parse_account_id(text: str) -> int | None:
    """Accept a Friend ID, a SteamID64, or a Dotabuff/OpenDota/STRATZ/Steam profile URL."""
    t = text.strip()
    m = re.search(r"(?:dotabuff\.com|opendota\.com|stratz\.com)/players/(\d+)", t)
    if not m:
        m = re.search(r"steamcommunity\.com/profiles/(\d+)", t)
    if m:
        n = int(m.group(1))
    elif t.isdigit():
        n = int(t)
    else:
        return None
    if n >= STEAM64_BASE:
        n -= STEAM64_BASE
    return n if 0 < n < 2**32 else None


def parse_match_id(text: str) -> int | None:
    m = re.search(r"(\d{6,12})", text or "")
    return int(m.group(1)) if m else None


@dataclass
class GroupMatch:
    match_id: int
    start_time: int
    friends: list[Friend]


class Service:
    def __init__(self, db: DB, od: OpenDota, roster: list[Friend] | None = None):
        self.db = db
        self.od = od
        self.roster = roster or []
        self._nudged: dict[int, float] = {}

    def nudge(self, account_ids) -> None:
        """Ask OpenDota (in the background) to pull these players' newest games from Valve.

        OpenDota only auto-fetches players who use its site, so without this a
        fresh game can take hours to appear. The refresh takes OpenDota a minute
        or so, so it helps the *next* lookup. At most once per player per 5 min.
        """
        now = time.time()
        for aid in account_ids:
            if now - self._nudged.get(aid, 0) > REFRESH_EVERY:
                self._nudged[aid] = now
                asyncio.create_task(self.od.refresh_player(aid))

    # -- basics --------------------------------------------------------------

    async def rate(self, match_id: int, force: bool = False) -> MatchRating | None:
        m = await self.od.match(match_id, force=force)
        return rate_match(m, await self.od.curves_for(m)) if m else None

    def friends_map(self) -> dict[int, str]:
        """{account_id: name} for everyone on the friend list."""
        return {f.account_id: f.name for f in self.roster}

    # -- one friend ----------------------------------------------------------

    async def last_match_id(self, account_id: int) -> int | None:
        self.nudge([account_id])
        recent = [r for r in await self.od.recent_matches(account_id, force=True) if is_real_game(r)]
        if not recent:
            return None
        return max(recent, key=lambda r: r.get("start_time") or 0)["match_id"]

    async def player_games(self, account_id: int, limit: int, force: bool = False) -> list[tuple[MatchRating, PlayerRating]]:
        recent = [r for r in await self.od.recent_matches(account_id, force=force) if is_real_game(r)]
        if len(recent) < limit:  # recentMatches has 20, some of them event games: look further back
            seen = {r["match_id"] for r in recent}
            try:
                older = await self.od.history(account_id, HISTORY_DAYS)
            except OpenDotaError:
                older = []
            recent += [r for r in older if is_real_game(r) and r["match_id"] not in seen]
        recent = sorted(recent, key=lambda r: -(r.get("start_time") or 0))[:limit]
        return await self._rate_for(account_id, [r["match_id"] for r in recent])

    # -- the group -----------------------------------------------------------

    async def group_matches(
        self, n: int, min_friends: int = 2, force: bool = False, required: list[Friend] | None = None
    ) -> list[GroupMatch]:
        """Newest matches where at least `min_friends` people from the list played
        (and all of `required`, if given).

        First looks through each friend's 20 most recent matches (OpenDota's
        recentMatches - the fast endpoint). If that doesn't find `n` games (event
        games or solo queue fill up the recent 20), it also looks through the
        last HISTORY_DAYS of everyone's match lists (cached, shared with /us).
        """
        if force:
            self.nudge(f.account_id for f in self.roster)
        results = await asyncio.gather(
            *(self.od.recent_matches(f.account_id, force=force) for f in self.roster), return_exceptions=True
        )
        if results and all(isinstance(r, BaseException) for r in results):
            raise OpenDotaError("OpenDota is not responding, try again in a minute")
        seen: dict[int, GroupMatch] = {}
        need = set(required or ())
        min_friends = max(min_friends, len(need))

        def add(lists: list) -> list[GroupMatch]:
            for f, rows in zip(self.roster, lists):
                if isinstance(rows, BaseException):
                    continue
                for r in filter(is_real_game, rows):
                    g = seen.setdefault(r["match_id"], GroupMatch(r["match_id"], r.get("start_time") or 0, []))
                    if f not in g.friends:
                        g.friends.append(f)
            together = [g for g in seen.values() if len(g.friends) >= min_friends and need <= set(g.friends)]
            return sorted(together, key=lambda g: -g.start_time)

        together = add(results)
        if len(together) < n:
            older = await asyncio.gather(
                *(self.od.history(f.account_id, HISTORY_DAYS) for f in self.roster), return_exceptions=True
            )
            together = add(older)
        return together[:n]

    async def group_history(
        self, n: int, force: bool = False, required: list[Friend] | None = None
    ) -> list[tuple[GroupMatch, MatchRating | None]]:
        groups = await self.group_matches(n, force=force, required=required)
        rated = await asyncio.gather(*(self.rate(g.match_id) for g in groups), return_exceptions=True)
        return [(g, r if isinstance(r, MatchRating) else None) for g, r in zip(groups, rated)]

    async def match_ids_since(self, account_id: int, days: int, cap: int = 25) -> list[int]:
        return [r["match_id"] for r in await self.od.matches_since(account_id, days, cap) if is_real_game(r)]

    async def period(self, days: int, progress: ProgressFn | None = None) -> list[dict]:
        """Everyone's games in the last `days` days, for /week and /month.

        Games several friends played together are fetched and rated once.
        `progress(done, total)` is awaited after each game is rated.
        """
        lists = await asyncio.gather(*(self.match_ids_since(f.account_id, days) for f in self.roster), return_exceptions=True)
        if lists and all(isinstance(r, BaseException) for r in lists):
            raise OpenDotaError("OpenDota is not responding, try again in a minute")
        ids_by_friend = [r if isinstance(r, list) else [] for r in lists]
        unique = list(dict.fromkeys(mid for ids in ids_by_friend for mid in ids))

        done = 0

        async def one(mid: int) -> MatchRating | None:
            nonlocal done
            try:
                return await self.rate(mid)
            except OpenDotaError:
                return None
            finally:
                done += 1
                if progress:
                    await progress(done, len(unique))

        rated = dict(zip(unique, await asyncio.gather(*(one(mid) for mid in unique))))
        rows = []
        for f, ids in zip(self.roster, ids_by_friend):
            games = []
            for mid in ids:
                mr = rated.get(mid)
                p = mr.player_by_account(f.account_id) if mr and is_real_game(vars(mr)) else None
                if p:
                    games.append((mr, p))
            rows.append({"name": f.name, "games": games})
        return rows

    async def _rate_for(self, account_id: int, match_ids: list[int]) -> list[tuple[MatchRating, PlayerRating]]:
        rated = await asyncio.gather(*(self.rate(mid) for mid in match_ids), return_exceptions=True)
        out = []
        for mr in rated:
            if isinstance(mr, MatchRating) and is_real_game(vars(mr)):
                p = mr.player_by_account(account_id)
                if p:
                    out.append((mr, p))
        return out

import asyncio
import copy

import httpx

from bot.db import DB
from bot.opendota import BASE, OpenDota
from bot.service import Friend, Service, find_friend
from tests.conftest import BASE_MATCH


def run(coro):
    return asyncio.run(coro)


def make_service(tmp_path, handler):
    async def build():
        db = DB(str(tmp_path / "t.sqlite3"))
        await db.open()
        od = OpenDota(db)
        od.client = httpx.AsyncClient(base_url=BASE, transport=httpx.MockTransport(handler))
        return db, od, Service(db, od)

    return build()


def test_last_match_flow_and_cache(tmp_path):
    calls = []
    raw = copy.deepcopy(BASE_MATCH)
    raw["players"][0]["huge_log"] = ["x"] * 1000  # should be stripped before caching

    def handler(req: httpx.Request):
        calls.append(req.url.path)
        if req.url.path.endswith("/recentMatches"):
            return httpx.Response(200, json=[{"match_id": 1, "start_time": 1}, {"match_id": 8000000001, "start_time": 2}])
        if req.url.path.endswith("/matches/8000000001"):
            return httpx.Response(200, json=raw)
        return httpx.Response(404)

    async def go():
        db, od, svc = await make_service(tmp_path, handler)
        mid = await svc.last_match_id(1000)
        assert mid == 8000000001
        m = await svc.rate(mid)
        assert m.player_by_account(1000).verdict == "Threw?"

        cached = await db.cache_get(f"match4:{mid}", None)
        assert "huge_log" not in cached["players"][0]

        await svc.rate(mid)  # second call served from cache
        assert calls.count("/api/matches/8000000001") == 1
        await od.close()
        await db.close()

    run(go())


def test_rate_limit_retry(tmp_path):
    n = {"hits": 0}

    def handler(req):
        n["hits"] += 1
        if n["hits"] == 1:
            return httpx.Response(429)
        return httpx.Response(200, json=[{"id": 1, "localized_name": "Anti-Mage"}])

    async def go():
        db, od, _ = await make_service(tmp_path, handler)
        import bot.opendota as mod

        real_sleep = mod.asyncio.sleep
        mod.asyncio.sleep = lambda s: real_sleep(0)
        try:
            assert await od.hero_name(1) == "Anti-Mage"
        finally:
            mod.asyncio.sleep = real_sleep
        await od.close()
        await db.close()

    run(go())


def test_stub_match_is_not_rated_or_cached(tmp_path):
    stub = {"match_id": 5, "duration": 0, "players": [{"player_slot": s, "hero_id": 0} for s in (0, 1, 2, 3, 4, 128, 129, 130, 131, 132)]}

    async def go():
        db, od, svc = await make_service(tmp_path, lambda req: httpx.Response(200, json=stub))
        assert await svc.rate(5) is None
        assert await db.cache_get("match4:5", None) is None
        await od.close()
        await db.close()

    run(go())


ROSTER = [Friend(55775392, "Nick"), Friend(129229916, "GS Smurf"), Friend(103826341, "GS"), Friend(72621204, "QG")]


def test_find_friend():
    assert find_friend(ROSTER, "nick").name == "Nick"
    assert find_friend(ROSTER, "GS").name == "GS"  # exact beats prefix
    assert find_friend(ROSTER, "smurf").name == "GS Smurf"
    assert find_friend(ROSTER, "g") == [ROSTER[1], ROSTER[2]]  # ambiguous
    assert find_friend(ROSTER, "72621204").name == "QG"
    assert find_friend(ROSTER, "zzz") is None


def test_group_matches_needs_two_friends(tmp_path):
    recent = {
        55775392: [{"match_id": 3, "start_time": 300}, {"match_id": 2, "start_time": 200}, {"match_id": 1, "start_time": 100}],
        129229916: [{"match_id": 2, "start_time": 200}],
        103826341: [{"match_id": 1, "start_time": 100}, {"match_id": 9, "start_time": 900}],
        72621204: [{"match_id": 1, "start_time": 100}],
    }

    def handler(req):
        acc = int(req.url.path.split("/")[3])
        return httpx.Response(200, json=recent[acc])

    async def go():
        db, od, svc = await make_service(tmp_path, handler)
        svc.roster = ROSTER
        groups = await svc.group_matches(5)
        assert [g.match_id for g in groups] == [2, 1]  # 3 and 9 were solo games
        assert {f.name for f in groups[1].friends} == {"Nick", "GS", "QG"}
        await od.close()
        await db.close()

    run(go())


def test_parse_last_args():
    from bot.handlers import parse_args

    assert parse_args(None) == ("", 1)
    assert parse_args("nick") == ("nick", 1)
    assert parse_args("nick 5") == ("nick", 5)
    assert parse_args("5 gs smurf") == ("gs smurf", 5)
    assert parse_args("99") == ("", 30)  # capped at 30
    assert parse_args("55775392") == ("55775392", 1)  # big numbers are Friend IDs


def test_period_fetches_shared_games_once_and_reports_progress(tmp_path):
    import time

    calls = []
    raw = copy.deepcopy(BASE_MATCH)
    now = int(time.time())

    def handler(req: httpx.Request):
        calls.append(req.url.path)
        if req.url.path.endswith("/matches") and "/players/" in req.url.path:
            return httpx.Response(200, json=[{"match_id": 8000000001, "start_time": now - 3600}])
        if req.url.path.endswith("/matches/8000000001"):
            return httpx.Response(200, json=raw)
        return httpx.Response(404)

    async def go():
        db, od, svc = await make_service(tmp_path, handler)
        svc.roster = [Friend(1000, "Danil"), Friend(1129, "Ruslan")]  # same game, opposite teams
        seen = []

        async def progress(done, total):
            seen.append((done, total))

        rows = await svc.period(7, progress)
        await od.close()
        await db.close()
        return rows, seen

    rows, seen = run(go())
    assert calls.count("/api/matches/8000000001") == 1
    assert [len(r["games"]) for r in rows] == [1, 1]
    assert seen == [(1, 1)]


def test_old_unparsed_match_stays_cached(tmp_path):
    import time

    calls = []
    raw = copy.deepcopy(BASE_MATCH)
    raw["start_time"] = int(time.time()) - 2 * 86400  # ended two days ago, never parsed

    def handler(req: httpx.Request):
        calls.append(req.url.path)
        return httpx.Response(200, json=raw)

    async def go():
        db, od, svc = await make_service(tmp_path, handler)
        await od.match(8000000001)
        # pretend it was cached an hour ago: past the 10-minute window for fresh games
        await db.conn.execute("UPDATE cache SET fetched_at = fetched_at - 3600")
        await db.conn.commit()
        await od.match(8000000001)
        await od.close()
        await db.close()

    run(go())
    assert calls.count("/api/matches/8000000001") == 1


def test_find_friends_handles_names_with_spaces():
    from bot.service import find_friends

    roster = [Friend(1, "Nick"), Friend(2, "GS Smurf"), Friend(3, "GS"), Friend(4, "Andrew")]
    names = lambda text: [f.name for f in find_friends(roster, text)]  # noqa: E731
    assert names("nick andrew") == ["Nick", "Andrew"]
    assert names("gs smurf nick") == ["GS Smurf", "Nick"]
    assert names("gs nick") == ["GS", "Nick"]
    assert names("smurf, nick and andrew") == ["GS Smurf", "Nick", "Andrew"]
    assert names("nick nick") == ["Nick"]
    assert "No one called" in find_friends(roster, "nick bob")


def test_group_matches_with_required_friends(tmp_path):
    recent = {
        1000: [{"match_id": 1, "start_time": 30}, {"match_id": 2, "start_time": 20}, {"match_id": 3, "start_time": 10}],
        1001: [{"match_id": 1, "start_time": 30}, {"match_id": 3, "start_time": 10}],
        1002: [{"match_id": 1, "start_time": 30}, {"match_id": 2, "start_time": 20}],
    }

    def handler(req: httpx.Request):
        aid = int(req.url.path.split("/")[3])
        return httpx.Response(200, json=recent.get(aid, []))

    async def go():
        db, od, svc = await make_service(tmp_path, handler)
        a, b, c = Friend(1000, "A"), Friend(1001, "B"), Friend(1002, "C")
        svc.roster = [a, b, c]
        out = (
            [g.match_id for g in await svc.group_matches(5)],
            [g.match_id for g in await svc.group_matches(5, required=[a, b])],
            [g.match_id for g in await svc.group_matches(5, required=[a, b, c])],
            [g.match_id for g in await svc.group_matches(5, required=[c])],
        )
        await od.close()
        await db.close()
        return out

    every, ab, abc, c_only = run(go())
    assert every == [1, 2, 3]
    assert ab == [1, 3]
    assert abc == [1]
    assert c_only == [1, 2]  # C plus at least one other friend


def stratz_backup(rows_by_account, seen):
    """A Stratz client whose HTTP is mocked: returns `rows_by_account[id]` as matches."""
    import json

    from bot.stratz import Stratz

    def handler(req: httpx.Request):
        body = json.loads(req.content)
        seen.append(body["variables"])
        rows = rows_by_account.get(body["variables"]["id"], [])
        matches = [{"id": mid, "startDateTime": t} for mid, t in rows]
        return httpx.Response(200, json={"data": {"player": {"matches": matches}}})

    s = Stratz("test-token")
    s.client = httpx.AsyncClient(transport=httpx.MockTransport(handler), headers=s.client.headers)
    return s


def no_sleep():
    import bot.opendota as mod

    real = mod.asyncio.sleep
    mod.asyncio.sleep = lambda s: real(0)
    return lambda: setattr(mod.asyncio, "sleep", real)


def test_stratz_backup_when_opendota_lists_fail(tmp_path):
    import time

    now = int(time.time())
    raw = copy.deepcopy(BASE_MATCH)

    def handler(req: httpx.Request):
        if "/players/" in req.url.path:
            return httpx.Response(500, json={"error": "Internal Server Error"})
        if req.url.path.endswith("/matches/8000000001"):
            return httpx.Response(200, json=raw)
        return httpx.Response(404)

    async def go():
        db, od, svc = await make_service(tmp_path, handler)
        seen = []
        od.backup = stratz_backup({1000: [(8000000001, now - 3600), (7, now - 40 * 86400)]}, seen)
        restore = no_sleep()
        try:
            assert await svc.last_match_id(1000) == 8000000001  # /last, /ourlast
            ids = await svc.match_ids_since(1000, 7)  # /week, /month
        finally:
            restore()
        await od.close()
        await db.close()
        return ids, seen

    ids, seen = run(go())
    assert ids == [8000000001]  # the 40-day-old game is outside the week
    assert seen[0]["take"] == 20 and seen[0]["since"] is None
    assert seen[1]["since"] is not None and seen[1]["take"] == 25


def test_stratz_not_used_when_opendota_works(tmp_path):
    def handler(req: httpx.Request):
        return httpx.Response(200, json=[{"match_id": 5, "start_time": 1}])

    async def go():
        db, od, svc = await make_service(tmp_path, handler)
        seen = []
        od.backup = stratz_backup({}, seen)
        assert await svc.last_match_id(1000) == 5
        await od.close()
        await db.close()
        return seen

    assert run(go()) == []


def test_both_down_gives_the_opendota_error(tmp_path):
    import pytest

    from bot.opendota import OpenDotaError

    def handler(req: httpx.Request):
        return httpx.Response(500)

    async def go():
        db, od, svc = await make_service(tmp_path, handler)
        seen = []
        od.backup = stratz_backup({}, seen)

        def broken(req):
            return httpx.Response(200, text="You cannot use more than 2 IP Addresses every 15 minutes")

        od.backup.client = httpx.AsyncClient(transport=httpx.MockTransport(broken))
        restore = no_sleep()
        try:
            with pytest.raises(OpenDotaError):
                await svc.last_match_id(1000)
        finally:
            restore()
        await od.close()
        await db.close()

    run(go())


def test_event_and_bot_games_are_left_out(tmp_path):
    from bot.modes import is_real_game

    assert is_real_game({"game_mode": 22, "lobby_type": 7}) and is_real_game({"game_mode": 23, "lobby_type": 0})
    assert not is_real_game({"game_mode": 19, "lobby_type": 0})  # event (seasonal modes)
    assert not is_real_game({"game_mode": 15, "lobby_type": 0})  # custom
    assert not is_real_game({"game_mode": 99, "lobby_type": 0})  # a mode Valve adds later
    assert not is_real_game({"game_mode": 1, "lobby_type": 4})  # vs bots
    assert is_real_game({"match_id": 5})  # a row that doesn't say: keep it

    recent = [
        {"match_id": 8000000001, "start_time": 1, "game_mode": 22, "lobby_type": 7},
        {"match_id": 8000000002, "start_time": 2, "game_mode": 19, "lobby_type": 0},  # newest, but an event game
    ]
    event = {**copy.deepcopy(BASE_MATCH), "match_id": 8000000002, "game_mode": 19, "lobby_type": 0}

    def handler(req):
        p = req.url.path
        if p.endswith("/recentMatches"):
            return httpx.Response(200, json=recent)
        if p.endswith("/matches/8000000001"):
            return httpx.Response(200, json=BASE_MATCH)
        if p.endswith("/matches/8000000002"):
            return httpx.Response(200, json=event)
        return httpx.Response(404)

    async def go():
        db, od, svc = await make_service(tmp_path, handler)
        svc.roster = ROSTER
        assert await svc.last_match_id(1000) == 8000000001
        assert [m.match_id for m, _ in await svc.player_games(1000, 5)] == [8000000001]
        recent[0], recent[1] = {"match_id": 8000000001, "start_time": 1}, {"match_id": 8000000002, "start_time": 2}
        # Rows without a mode (STRATZ backup): the rated match still says, so it's dropped there
        assert [m.match_id for m, _ in await svc.player_games(1000, 5, force=True)] == [8000000001]
        await od.close()
        await db.close()

    run(go())


def test_group_matches_look_further_back_when_recent_games_are_events(tmp_path):
    ev = {"game_mode": 19, "lobby_type": 0}
    recent = {  # the recent 20 are full of event games
        55775392: [{"match_id": 9, "start_time": 900, **ev}, {"match_id": 3, "start_time": 300, "game_mode": 22}],
        103826341: [{"match_id": 9, "start_time": 900, **ev}],
        129229916: [], 72621204: [],
    }
    older = {
        55775392: [{"match_id": 3, "start_time": 300, "game_mode": 22}, {"match_id": 2, "start_time": 200, "game_mode": 22}],
        103826341: [{"match_id": 3, "start_time": 300, "game_mode": 22}, {"match_id": 2, "start_time": 200, "game_mode": 22}],
        129229916: [], 72621204: [],
    }

    def handler(req):
        acc = int(req.url.path.split("/")[3])
        return httpx.Response(200, json=(recent if req.url.path.endswith("/recentMatches") else older)[acc])

    async def go():
        db, od, svc = await make_service(tmp_path, handler)
        svc.roster = ROSTER
        assert [g.match_id for g in await svc.group_matches(5)] == [3, 2]
        assert [g.match_id for g in await svc.group_matches(1)] == [3]  # recent was enough: no history needed
        await od.close()
        await db.close()

    run(go())


def test_last_n_looks_past_the_recent_20(tmp_path):
    recent = [{"match_id": 8000000001, "start_time": 5, "game_mode": 22}] + [
        {"match_id": 100 + i, "start_time": 10 + i, "game_mode": 19} for i in range(19)  # events
    ]
    older = [{"match_id": 8000000001, "start_time": 5, "game_mode": 22}, {"match_id": 8000000002, "start_time": 4, "game_mode": 22}]

    def handler(req):
        p = req.url.path
        if p.endswith("/recentMatches"):
            return httpx.Response(200, json=recent)
        if p.endswith("/matches") and "/players/" in p:
            return httpx.Response(200, json=older)
        if p.endswith("/matches/8000000001"):
            return httpx.Response(200, json=BASE_MATCH)
        if p.endswith("/matches/8000000002"):
            return httpx.Response(200, json={**copy.deepcopy(BASE_MATCH), "match_id": 8000000002})
        return httpx.Response(404)

    async def go():
        db, od, svc = await make_service(tmp_path, handler)
        assert [m.match_id for m, _ in await svc.player_games(1000, 30)] == [8000000001, 8000000002]
        await od.close()
        await db.close()

    run(go())


def test_long_lists_are_cut_at_a_line_break():
    from bot.handlers import MAX_TEXT, fit

    text = "\n".join(f"{i}. <b>line</b> " + "x" * 80 for i in range(100))
    out = fit(text)
    assert len(out) <= MAX_TEXT and out.endswith("\n…") and out.split("\n")[-2].endswith("x")
    assert fit("short") == "short"

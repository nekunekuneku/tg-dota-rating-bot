"""/us: the story of friends playing together."""

import asyncio
import copy
import datetime as dt
import re

import httpx
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.methods import EditMessageText, SendMessage
from aiogram.types import CallbackQuery, Message, Update

from bot import us, us_text
from bot.db import DB
from bot.handlers import router
from bot.opendota import BASE, OpenDota
from bot.service import Friend, Service
from tests.conftest import BASE_MATCH
from tests.test_handlers import GROUP, NICK, FakeSession

A, B, C, D = Friend(1, "Ann"), Friend(2, "Bob"), Friend(3, "Cat"), Friend(4, "Dan")
ROSTER = [A, B, C, D]
T0 = 1_780_000_000
HEROES = {h: f"Hero{h}" for h in range(1, 40)}


def row(mid, start, side, won, hero, deaths=5, mode=22, duration=40 * 60, lobby=7):
    return {
        "match_id": mid, "start_time": start, "duration": duration, "player_slot": 0 if side else 128,
        "radiant_win": won if side else not won, "hero_id": hero, "kills": 5, "deaths": deaths, "assists": 5,
        "game_mode": mode, "lobby_type": lobby,
    }  # fmt: skip


def make_lists():
    """Ann + Bob: 12 games together (two nights), Cat joins some; Ann vs Bob once; extras apart."""
    lists = {1: [], 2: [], 3: [], 4: []}
    results = [True, True, True, False, False, False, False, True, True, False, True, True]
    for i, won in enumerate(results):
        night = 0 if i < 6 else 1
        start = T0 + night * 86400 + (i % 6) * 2700
        lists[1].append(row(100 + i, start, True, won, hero=1 if i % 2 else 2, deaths=3 if won else 9))
        lists[2].append(row(100 + i, start, True, won, hero=5 if i < 4 else 6, deaths=4))
        if i % 3 == 0:
            lists[3].append(row(100 + i, start, True, won, hero=7))
    # Ann and Bob on opposite teams: Ann wins
    lists[1].append(row(200, T0 + 9 * 86400, True, True, hero=3))
    lists[2].append(row(200, T0 + 9 * 86400, False, False, hero=8))
    # Ann alone: 3 losses. Bob alone: 2 wins
    lists[1] += [row(300 + i, T0 + 20 * 86400 + i * 3000, True, False, hero=3) for i in range(3)]
    lists[2] += [row(400 + i, T0 + 21 * 86400 + i * 3000, True, True, hero=8) for i in range(2)]
    # Not real games: bots lobby, remake
    lists[1].append(row(500, T0, True, True, hero=1, lobby=4))
    lists[1].append(row(501, T0, True, True, hero=1, duration=120))
    lists[2] += [row(500, T0, True, True, hero=1, lobby=4), row(501, T0, True, True, hero=1, duration=120)]
    return lists


def story_for(named=(A, B)):
    by = us.index(make_lists())
    games = us.together(list(named), ROSTER, by)
    return us.analyze(list(named), ROSTER, by, games)


def test_together_apart_and_rivalry():
    s = story_for()
    assert s.record.n == 12 and str(s.record) == "7–5"
    assert all(g.match_id < 200 for g in s.games)  # not the opposite-team game, bots or remakes
    assert str(s.apart[1]) == "0–3" and str(s.apart[2]) == "2–0"  # the shared game 200 isn't "apart"
    assert str(s.plus["Cat"]) == "1–3" and s.just_us.n == 8
    (a, b, r), = s.rivalry
    assert (a, b, str(r)) == (A, B, "1–0")


def test_heroes_streaks_and_nights():
    s = story_for()
    assert str(s.heroes[1][2]) == "4–2" and str(s.heroes[1][1]) == "3–3"
    assert str(s.combos[(2, 5)]) == "2–0"
    assert (s.win_streak.n, s.loss_streak.n) == (3, 4)
    assert s.current == (True, 2)
    assert [str(x.rec) for x in s.sessions] == ["3–3", "4–2"]
    assert str(s.after_two_losses) == "0–1"  # the game after LL on night one
    assert s.late.n == 6 and s.early.n == 6
    assert s.feeders[1] == (3.0, 9.0)


def test_ratings_find_the_carry_and_throws():
    s = story_for()
    raws = []
    for g in s.games[:3]:
        m = copy.deepcopy(BASE_MATCH)
        m["match_id"] = g.match_id
        m["players"][0]["account_id"], m["players"][1]["account_id"] = 1, 2  # Radiant, lost
        m["radiant_gold_adv"] = [0, 5000, 9000, 2000, -6000]
        raws.append(m)
    for g in s.games[:3]:
        g.radiant = True
    us.add_ratings(s, raws)
    assert s.rated == 3 and s.rated_wins == 0
    assert s.carries[2].top == 3 and s.carries[1].bottom == 3  # slot 0 fed, slot 1 farmed
    assert len(s.throws) == 3 and s.throws[0][1] == 9000


def plain(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html)


def test_story_and_every_chapter_render():
    s = story_for()
    text = plain(us_text.story(s, HEROES))
    assert "Ann + Bob" in text and "12 games together" in text and "7–5" in text
    for key, label in us_text.CHAPTERS:
        out = us_text.chapter(s, key, HEROES)
        assert label in out and "{" not in out, key
    assert "Ann 1–0 Bob" in plain(us_text.chapter(s, "r", HEROES))
    assert "+ Cat: 1–3" in plain(us_text.chapter(s, "t", HEROES))
    assert us_text.story(s, HEROES) == us_text.story(s, HEROES)  # stable jokes


def test_never_played_together():
    s = story_for((A, D))
    text = us_text.story(s, HEROES)
    assert s.record.n == 0 and ("Not a single game" in text or "Zero games" in text)
    s = story_for((A, B, C))
    assert s.record.n == 4  # Cat was in 4 of the games


def test_never_met_rivalry_line():
    s = story_for((A, C))
    assert all(r.n == 0 for _, _, r in s.rivalry)
    assert "vs" in plain(us_text.chapter(s, "r", HEROES))


def test_pairs():
    rows = us.pair_records(ROSTER, us.index(make_lists()))
    best = us_text.sort_pairs(rows, 2)
    assert [t[2].rate for t in best] == sorted((t[2].rate for t in best), reverse=True)
    assert str(next(r for a, b, r in rows if (a, b) == (A, B))) == "7–5"
    card = plain(us_text.pairs_card(best))
    assert "Ann + Bob: 7–5" in card


# -- through the bot ---------------------------------------------------------------


def test_us_command_and_chapter_buttons(tmp_path):
    lists = make_lists()
    calls = []
    us._memo.clear()

    def od_handler(req: httpx.Request):
        p = req.url.path
        calls.append(p)
        m = re.match(r"/api/players/(\d+)/matches", p)
        if m:
            assert req.url.params.get("significant") == "0" and "hero_id" in req.url.params.get_list("project")
            return httpx.Response(200, json=lists[int(m.group(1))])
        if p == "/api/players/1/heroes":
            assert req.url.params.get_list("included_account_id") == ["2"]
            return httpx.Response(200, json=[{"hero_id": 9, "against_games": 4, "against_win": 0}])
        if p.startswith("/api/matches/"):
            m = copy.deepcopy(BASE_MATCH)
            m["match_id"] = int(p.rsplit("/", 1)[1])
            m["players"][0]["account_id"], m["players"][1]["account_id"] = 1, 2
            return httpx.Response(200, json=m)
        if p == "/api/heroes":
            return httpx.Response(200, json=[{"id": h, "localized_name": n} for h, n in HEROES.items()])
        return httpx.Response(200, json={})

    async def go():
        db = DB(str(tmp_path / "u.sqlite3"))
        await db.open()
        od = OpenDota(db)
        od.client = httpx.AsyncClient(base_url=BASE, transport=httpx.MockTransport(od_handler))
        session = FakeSession()
        bot = Bot("42:TEST", session=session, default=DefaultBotProperties(parse_mode="HTML"))
        dp = Dispatcher(svc=Service(db, od, ROSTER))
        router._parent_router = None  # the module-level router was attached by another test's Dispatcher
        dp.include_router(router)
        uid = iter(range(1, 1000))

        async def say(text):
            m = Message(message_id=next(uid), date=dt.datetime.now(), chat=GROUP, from_user=NICK, text=text)
            await dp.feed_update(bot, Update(update_id=next(uid), message=m))
            return [x for x in session.sent if isinstance(x, (SendMessage, EditMessageText))][-1]

        async def tap(data):
            msg = Message(message_id=99, date=dt.datetime.now(), chat=GROUP, text="card")
            cb = CallbackQuery(id="1", from_user=NICK, chat_instance="x", message=msg, data=data)
            await dp.feed_update(bot, Update(update_id=next(uid), callback_query=cb))
            return [x for x in session.sent if isinstance(x, (SendMessage, EditMessageText))][-1]

        try:
            card = await say("/us ann bob")
            assert isinstance(card, EditMessageText)  # the "Reading…" message, edited into the story
            assert "12 games together" in card.text and "Hero9" in card.text  # the nemesis
            buttons = [b.callback_data for row in card.reply_markup.inline_keyboard for b in row]
            assert buttons[0] == "u:0.1:h" and len(buttons) == len(us_text.CHAPTERS)
            n_calls = len(calls)
            heroes_page = await tap("u:0.1:h")
            assert "Heroes" in heroes_page.text and len(calls) == n_calls  # memoized: no new requests
            assert any(b.callback_data == "u:0.1:o" for row in heroes_page.reply_markup.inline_keyboard for b in row)
            assert "Rivalry" in (await tap("u:0.1:r")).text

            r = await say("/us")
            assert "duos" in r.text and r.reply_markup.inline_keyboard[0][0].callback_data.startswith("v:")
            r = await say("/us ann")
            assert "Ann's duo partners" in plain(r.text) and "Bob" in r.text
            assert "No one" in (await say("/us ann zed")).text
        finally:
            await od.close()
            await db.close()

    asyncio.run(go())


# -- headline stats --------------------------------------------------------------


def test_when_x_does_y():
    s = story_for()
    rec = {(n, label): str(r) for n, label, r in s.conditions}
    assert rec[("Ann", "dies 3 times or fewer")] == "7–0"  # Ann dies 3 in wins, 9 in losses
    assert ("Ann", "dies 10+ times") not in rec
    lines = [t for _, t in us_text.conditions(s)]
    assert any("When Ann dies 3 times or fewer, you're 7–0" in t for t in lines)
    lose = [t for _, t in us_text.conditions(s, wins=False)]
    assert lose and all("When Ann" in t for t in lose)  # Ann dies 9 in every loss
    assert sum("Ann dies" in t for t in lose) == 1  # "dies 8+" and "dies 10+" don't both show
    page = plain(us_text.chapter(s, "w", HEROES))
    assert "How you win" in page and "How you lose" in page and "❌ When Ann" in page


def test_bench_hero_and_drought():
    s = story_for()
    s.heroes[1] = {1: us.Rec(2, 5), 2: us.Rec(3, 0)}
    (spam, sr), (gem, gr) = us_text.bench(s, 1)
    assert (spam, gem) == (1, 2)
    p = s.profiles[1]
    p.drought = (3, int(s.now) - 10 * 86400, 7)
    assert "Last Hero3 win: 10 days ago, 7 Hero3 losses since" in us_text.drought_line(s, 1, HEROES)
    p.drought = (4, None, 5)
    assert "0–5 on Hero4" in us_text.drought_line(s, 1, HEROES)


def test_robbed_passenger_and_awards():
    s = story_for()
    a, b = s.carries[1], s.carries[2]
    a.robbed, b.passenger = 3, 2
    for c, deaths, gpm in ((a, 9, 300), (b, 2, 600)):
        for _ in range(3):
            c.scores.append(50)
            c.add_stat("deaths", deaths)
            c.add_stat("gpm", gpm)
    s.rated = 3
    text = plain("\n".join(us_text.carries_chapter(s)))
    assert "Robbed: Ann lost 3 games" in text and "Passenger: Bob won 2 games" in text
    got = plain("\n".join(us_text.awards(s)))
    assert "Grey Screen Enthusiast: Ann, 9.0 deaths a game" in got and "Farmville: Bob, 600 GPM" in got


def test_personal_award_lines_and_no_repeats():
    mic = Friend(55636689, "Mic")
    s = story_for((A, B))
    s.carries = {mic.account_id: us.Carry("Mic"), 2: us.Carry("Bob")}
    for c, gpm in ((s.carries[mic.account_id], 700), (s.carries[2], 300)):
        for _ in range(3):
            for key in ("gpm", "kills", "assists", "dmg"):
                c.add_stat(key, gpm)
    got = plain("\n".join(us_text.awards(s)))
    assert "Farmville: Mic" in got and ("small camp" in got.split("Farmville")[1].split("\n")[0])
    anys = [x for x in us_text.PERSONAL_AWARDS[mic.account_id]["any"] if x in got]
    assert len(anys) <= 1  # the catch-all personal line shows up once at most


def test_player_types_are_different_where_possible():
    s = story_for()
    for p in s.profiles.values():
        p.kills, p.deaths, p.assists, p.per_session, p.heroes = 12, 1, 1, 1, {}  # both clear "main characters"
        p.midnight = us.Rec()
    s.profiles[2].deaths = 7  # Bob is nearly a donor (7 of 7.5)
    types = dict(us_text.player_types(s))
    assert types == {1: "main", 2: "donor"}  # Bob gets the near miss, not a second "main"
    line = plain(us_text.type_line(s, 1, types[1], HEROES))
    assert line.startswith("Ann: 12.0 kills a game.") and "The " not in line.split(".")[0]


def test_form_and_prediction():
    s = story_for()
    s.profiles[1].form = (us.Rec(8, 2), us.Rec(2, 8))
    s.profiles[2].form = (us.Rec(2, 8), us.Rec(8, 2))
    text = plain("\n".join(us_text.form_lines(s)))
    assert "Ann 80% → 20%" in text and ("swapped places" in text or "passing the torch" in text)
    # Right after the last game of a night with 2 losses at the end, the tilt counts
    last = s.games[0]
    p = us.predict(s, now=last.start + last.duration + 600)
    assert p.nth == 7 and p.losses == 0 and 3 <= p.pct <= 97
    for g in s.games[:2]:
        g.won = False
    p = us.predict(s, now=last.start + last.duration + 600)
    assert p.losses == 3 and "the tilt hurts" in p.reasons  # the game before those two was a loss too
    assert "🔮 Queue now" in us_text.prediction_line(s)
    p = us.predict(s, now=last.start + 30 * 86400)  # a new night
    assert p.nth == 1 and p.losses == 0

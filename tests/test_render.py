import re

from bot import render
from bot.handlers import kb_summary
from bot.scoring import rate_match

HEROES = {11: "Shadow Fiend", 1: "Anti-Mage", 2: "Axe", 26: "Lion", 5: "Crystal Maiden",
          42: "Wraith King", 86: "Rubick", 49: "Dragon Knight", 14: "Pudge", 50: "Dazzle"}  # fmt: skip
FRIENDS = {1000: "Danil", 1129: "Ruslan"}


def visible(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html)


def test_summary_is_compact(match):
    m = rate_match(match)
    text = render.summary(m, HEROES, FRIENDS)
    print("\n" + visible(text))
    assert len(text.splitlines()) <= 14
    assert "Danil" in text and "Ruslan" in text
    assert "Friends on both sides" in text  # Danil is Radiant, Ruslan is Dire
    assert "Replay not parsed yet" in text


def stats_then_comments(text):
    """Split the card body into the stats block and the comments block."""
    blocks = [b.splitlines() for b in text.split("\n\n")]
    return blocks[1], blocks[2]


def test_squad_loss_rules(match):
    # Radiant lost. 1000 = feeder (7), 1001 = Anti-Mage (69), 1003 = Lion (58)
    friends = {1000: "Danil", 1001: "Ruslan", 1003: "Mic"}
    text = visible(render.summary(rate_match(match), HEROES, friends))
    print("\n" + text)
    assert text.startswith("❌ We lost as Radiant")
    stats, comments = stats_then_comments(text)
    assert [l.split(" (")[0] for l in stats] == ["Ruslan", "Mic", "Danil"]  # best first
    assert all("/" in l for l in stats)  # KDA on every stats line
    assert comments[0].startswith("👍 Best of us: Ruslan — ")
    assert comments[1].startswith("🔸 Mic — ")  # above normal (58): a light jab, not a roast
    assert comments[2].startswith("🗑 Griefer: Danil — ")
    assert "MVP" not in text and "Best on losing side" not in text  # no comments on randoms


def test_squad_win_rules(match):
    # Dire won. 1128 = Wraith King (match MVP, 88), 1129 = Rubick (79), 1132 = Dazzle (64)
    friends = {1128: "Nick", 1129: "Andrew", 1132: "QG"}
    text = visible(render.summary(rate_match(match), HEROES, friends))
    print("\n" + text)
    assert text.startswith("✅ We won as Dire")
    stats, comments = stats_then_comments(text)
    assert len(stats) == 3
    assert comments[0].startswith("⭐ MVP: Nick — ")
    assert comments[1].startswith("🔸 QG — ")  # 64: no "got carried", just their weakest stat
    assert len(comments) == 2  # Andrew, in the middle, gets nothing


def test_win_best_not_mvp_and_carried_with_bad_stat(match):
    for p in match["players"]:
        if p["player_slot"] == 132:
            p.update(deaths=20, assists=2)  # push QG below normal
    friends = {1129: "Andrew", 1132: "QG"}
    text = visible(render.summary(rate_match(match), HEROES, friends))
    print("\n" + text)
    _, comments = stats_then_comments(text)
    assert comments[0].startswith("💪 Best of us: Andrew — ")
    assert comments[1].startswith("🎒 Got carried: QG — ")


def test_worst_friend_label_matches_how_bad(match):
    m = rate_match(match)
    r = m.player_by_slot(132)  # winner
    want = [(20, "got carried"), (40, "passenger"), (55, "weakest link"), (70, "")]
    for score, tag in want:
        r.score = score
        assert render.tier(r, render.WIN_TIERS)[1] == tag, score
    r = m.player_by_slot(1)  # loser
    r.verdict = "OK"
    for score, tag in [(25, "griefer"), (35, "anchor"), (45, "weakest link"), (60, "")]:
        r.score = score
        assert render.tier(r, render.LOSS_TIERS)[1] == tag, score
    r.score, r.verdict = 35, "Threw?"
    assert render.tier(r, render.LOSS_TIERS)[1] == "griefer"


def test_meh_lines_always_fill_in(match):
    from bot import roasts
    m = rate_match(match)
    for r in m.players:
        for c in r.components:
            for seed in range(20):
                out = roasts.meh(c, str(seed), {"hero": "Pudge", "name": "Bob"})
                assert "{" not in out and out, out


def test_all_players_and_why(match):
    m = rate_match(match)
    table = render.all_players(m, HEROES, FRIENDS)
    print("\n" + visible(table))
    for pre in re.findall(r"<pre>(.*?)</pre>", table, re.S):
        for row in pre.splitlines():
            assert len(row) <= 34, row  # fits a phone screen in monospace
    why = render.why(m, m.player_by_slot(0), HEROES, FRIENDS)
    print("\n" + visible(why))
    assert "weight" in why and "⚠️" in why


def test_keyboard_callback_data_fits(match):
    m = rate_match(match)
    kb = kb_summary(m, HEROES, FRIENDS)
    for row in kb.inline_keyboard:
        for b in row:
            assert len(b.callback_data.encode()) <= 64


def test_profile_and_week(match):
    m = rate_match(match)
    games = [(m, m.player_by_slot(0)), (m, m.player_by_slot(129))]
    print("\n" + visible(render.profile("Danil", games, HEROES)))
    rows = [
        {"name": "Danil", "games": [(m, m.player_by_slot(0)), (m, m.player_by_slot(1))]},
        {"name": "Ruslan", "games": [(m, m.player_by_slot(129)), (m, m.player_by_slot(128))]},
        {"name": "Ghost", "games": []},
    ]
    week = render.week(rows, HEROES, 7)
    print("\n" + visible(week))
    assert "Carry of the week: Ruslan" in visible(week)
    assert "Ghost" not in week


def test_ability_draft_lists_drafted_skills(match):
    names = {5427: "Thunder Clap", 5428: "Vengeance Aura", 5429: "Nether Swap", 5609: "Gust"}
    for p in match["players"]:
        if p["player_slot"] == 128:
            # repeats and talents (6565 isn't in the names map) are dropped
            p["ability_upgrades_arr"] = [5427, 5609, 5427, 5428, 5429, 6565, 5429]
    friends = {1128: "Nick"}

    match["game_mode"] = 18
    text = visible(render.summary(rate_match(match), HEROES, friends, names))
    print("\n" + text)
    assert "🎲 Thunder Clap · Gust · Vengeance Aura · Nether Swap" in text

    match["game_mode"] = 22  # not AD: no skills line even if names are passed
    assert "🎲" not in render.summary(rate_match(match), HEROES, friends, names)


def test_lists_tag_game_mode(match):
    rated = []
    for mode, lobby in [(18, 0), (22, 7), (22, 0), (23, 0), (2, 7), (2, 0)]:
        match["game_mode"], match["lobby_type"] = mode, lobby
        m = rate_match(match)
        rated.append((m, m.player_by_slot(0)))
    text = visible(render.history("Danil", rated, HEROES))
    print("\n" + text)
    tags = [l.split("(")[1].split(")")[0] for l in text.splitlines() if l[:1].isdigit()]
    assert tags == ["AD", "R", "N", "T", "R", "CM"]


def test_week_links_game_and_shame(match):
    from bot.handlers import kb_highlights

    m = rate_match(match)
    rows = [
        {"name": "Danil", "games": [(m, m.player_by_slot(0)), (m, m.player_by_slot(1))]},
        {"name": "Ruslan", "games": [(m, m.player_by_slot(129)), (m, m.player_by_slot(128))]},
    ]
    week = render.week(rows, HEROES, 7)
    assert week.count('href="https://www.opendota.com/matches/8000000001"') == 2
    month = visible(render.week(rows, HEROES, 30))
    assert "Shame of the month" in month and "of the week" not in month
    # same match for both here, so only one button
    assert [b.callback_data for b in kb_highlights(rows, 7).inline_keyboard[0]] == ["o:8000000001"]


def test_breakdown_uses_quote_blocks_and_valid_html(match):
    """Each stat's detail goes in a <blockquote> so wrapped lines stay indented."""
    from html.parser import HTMLParser

    m = rate_match(match)
    text = render.why(m, m.player_by_slot(0), HEROES, FRIENDS)
    r = m.player_by_slot(0)
    assert text.count("<blockquote>") == len(r.components) == text.count("</blockquote>")
    assert "Stuns &amp; healing" in text or "Stuns & healing" not in text

    class Check(HTMLParser):
        def __init__(self):
            super().__init__()
            self.stack = []

        def handle_starttag(self, tag, attrs):
            self.stack.append(tag)

        def handle_endtag(self, tag):
            assert self.stack and self.stack.pop() == tag, tag

    c = Check()
    c.feed(text)
    assert not c.stack


def test_squad_summary_averages_and_head_to_head():
    from types import SimpleNamespace as NS

    def game(**scores):
        ids = {"gs": 1, "nick": 2, "kawch": 3}
        return NS(players=[NS(account_id=ids[k], score=v) for k, v in scores.items()])

    friends = {1: "GS", 2: "Nick", 3: "Kawch"}
    games = [game(gs=81, nick=73), game(gs=58, nick=47), game(gs=50, nick=62), game(gs=71, nick=71, kawch=15)]
    pair = render.squad_summary(games, {1: "GS", 2: "Nick"})
    assert pair[1:] == ["📊 <b>Across these 4</b>", "GS: avg <b>65</b>", "Nick: avg <b>63</b>", "🆚 GS outscored Nick in 2 of 4 (1 tie)"]
    everyone = render.squad_summary(games, friends)
    assert "Kawch: avg <b>15</b> · top scorer 0× · 1 game" in everyone
    assert "GS: avg <b>65</b> · top scorer 2×" in everyone  # the 71-71 tie counts for nobody
    assert render.squad_summary(games[:2], friends) == []  # too few to sum up

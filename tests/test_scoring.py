from bot import scoring
from bot.benchmarks import fill_benchmarks, percentile_of
from bot.scoring import WEIGHTS, around_norm, infer_positions, rate_match
from bot.service import parse_account_id, parse_match_id


def test_weights_sum_to_100():
    for pos, w in WEIGHTS.items():
        assert sum(w.values()) == 100, pos


def test_around_norm_is_centered():
    assert around_norm(1.0, 1.0, 0.5) == 50
    assert around_norm(1.5, 1.0, 0.5) > 85
    assert around_norm(0.5, 1.0, 0.5) < 15
    assert around_norm(3, 1.0, 0.5, higher_is_better=False) < 5


def test_positions_tie_on_last_hits_falls_back_to_net_worth(match):
    radiant = [p for p in match["players"] if p["player_slot"] < 128]  # all 200 LH in the fixture
    pos = infer_positions(radiant, 40)
    assert pos[1] == (1, "last hits")  # richest
    assert pos[4] == (5, "last hits")  # poorest


# Radiant of match 9072914350: GS Smurf's Invoker was richer from kills,
# but QG's Spirit Breaker took more creeps and was the real pos 3.
REAL_TEAM = [
    {"player_slot": 0, "net_worth": 20109, "last_hits": 294, "lane_role": 2},  # Nick, mid
    {"player_slot": 1, "net_worth": 13054, "last_hits": 49, "lane_role": 3},  # GS Smurf
    {"player_slot": 2, "net_worth": 12330, "last_hits": 78, "lane_role": 3},  # QG
    {"player_slot": 3, "net_worth": 21306, "last_hits": 290, "lane_role": 1},
    {"player_slot": 4, "net_worth": 10092, "last_hits": 19, "lane_role": 1},
]


def test_offlane_core_is_who_farmed_not_who_got_kills():
    pos = {s: p for s, (p, _) in infer_positions(REAL_TEAM, 33).items()}
    assert pos[2] == 3 and pos[1] == 4


def test_offlane_core_without_replay():
    team = [{k: v for k, v in p.items() if k != "lane_role"} for p in REAL_TEAM]
    pos = {s: p for s, (p, _) in infer_positions(team, 33).items()}
    assert pos[2] == 3 and pos[1] == 4


def test_last_hits_at_10_min_win_over_totals():
    team = [dict(p) for p in REAL_TEAM]
    team[1]["lh_t"] = [0] * 10 + [40]  # GS out-farmed QG in lane...
    team[2]["lh_t"] = [0] * 10 + [15]  # ...even though QG ended with more
    pos = {s: p for s, (p, _) in infer_positions(team, 33).items()}
    assert pos[1] == 3 and pos[2] == 4


def test_positions_by_lane():
    team = [
        {"player_slot": 0, "net_worth": 15000, "lane_role": 2},
        {"player_slot": 1, "net_worth": 20000, "lane_role": 1},
        {"player_slot": 2, "net_worth": 6000, "lane_role": 1},
        {"player_slot": 3, "net_worth": 14000, "lane_role": 3},
        {"player_slot": 4, "net_worth": 7000, "lane_role": 3},
    ]
    pos = {s: p for s, (p, _) in infer_positions(team, 40).items()}
    assert pos == {0: 2, 1: 1, 2: 5, 3: 3, 4: 4}


def test_feeder_gets_threw_and_most_blame(match):
    m = rate_match(match)
    feeder = m.player_by_slot(0)
    assert not feeder.won
    assert feeder.score < scoring.THREW_SCORE
    assert len(feeder.failures) >= 2
    assert feeder.verdict == "Threw?"
    assert m.threw[0] is feeder
    losers = [p for p in m.players if not p.won]
    assert feeder.blame == max(p.blame for p in losers)
    assert abs(sum(p.blame for p in losers) - 1) < 0.02


def test_bad_kda_alone_is_not_threw(match):
    """A support with many deaths but fine everything else is not 'Threw?'."""
    m = rate_match(match)
    sup = m.player_by_slot(4)  # 3/9/9 pos 5
    assert sup.verdict != "Threw?"


def test_mvp_and_best_loser(match):
    m = rate_match(match)
    assert m.mvp.slot == 128
    assert m.mvp.verdict == "Carried"
    assert m.best_loser.slot == 1


def test_unparsed_skips_vision_and_rescales(match):
    m = rate_match(match)
    pos5 = next(p for p in m.players if p.position == 5 and p.won)
    assert "vision" in pos5.skipped
    assert not m.parsed
    assert 0 < m.confidence < 1


def test_parsed_counts_vision(match):
    match["version"] = 21
    for p in match["players"]:
        p.update(obs_placed=2, sen_placed=3, stuns=30.0)
    sup = next(p for p in match["players"] if p["player_slot"] == 132)
    sup.update(obs_placed=14, sen_placed=16, observer_kills=4, stuns=60.0)
    m = rate_match(match)
    assert m.parsed
    r = m.player_by_slot(132)
    vision = next(c for c in r.components if c.key == "vision")
    assert vision.score > 70
    assert not r.skipped


def test_missing_benchmarks_still_scores(match):
    for p in match["players"]:
        p.pop("benchmarks")
    m = rate_match(match)
    for p in m.players:
        assert 0 <= p.score <= 100
        assert {"kp", "deaths"} <= {c.key for c in p.components}


def test_benchmark_fallback():
    points = [{"percentile": x / 10, "value": 300 + 50 * x} for x in range(1, 10)]
    assert percentile_of(300 + 50 * 5, points) == 0.5
    assert 0.5 < percentile_of(560, points) < 0.6
    assert percentile_of(10_000, points) == 1.0
    assert percentile_of(0, points) == 0.0

    m = {"duration": 2400, "players": [{"hero_id": 1, "gold_per_min": 550, "xp_per_min": 0}]}
    fill_benchmarks(m, {1: {"result": {"gold_per_min": points}}})
    assert m["players"][0]["benchmarks"]["gold_per_min"]["pct"] == 0.5


def test_parse_ids():
    assert parse_account_id("123456789") == 123456789
    assert parse_account_id("76561198083722517") == 123456789
    assert parse_account_id("https://www.dotabuff.com/players/123456789") == 123456789
    assert parse_account_id("https://steamcommunity.com/profiles/76561198083722517/") == 123456789
    assert parse_account_id("https://steamcommunity.com/id/vanity") is None
    assert parse_account_id("hello") is None
    assert parse_match_id("https://www.opendota.com/matches/8012345678") == 8012345678


def test_stuns_judged_per_hero(match):
    """Heroes without real stuns skip the stun part; stunners are held to their hero's normal."""
    from bot.hero_stuns import NO_STUN_BELOW, STUNS_PER_MIN

    assert STUNS_PER_MIN[77] < NO_STUN_BELOW  # Lycan
    assert STUNS_PER_MIN[26] > 1.5  # Lion

    match["version"] = 21  # parsed
    p = match["players"][5]  # a winner, so nothing else about the game changes
    p.update(hero_id=77, stuns=0)  # Lycan with no stuns
    r = rate_match(match).player_by_slot(p["player_slot"])
    assert "impact" not in [c.key for c in r.components]

    p.update(hero_id=26, stuns=0)  # Lion with no stuns: that is bad
    r = rate_match(match).player_by_slot(p["player_slot"])
    impact = next(c for c in r.components if c.key == "impact")
    assert impact.score < 20 and "normal for the hero" in impact.detail

    p.update(stuns=STUNS_PER_MIN[26] * 40)  # exactly a normal Lion over 40 minutes
    r = rate_match(match).player_by_slot(p["player_slot"])
    assert round(next(c for c in r.components if c.key == "impact").score) == 50


def test_light_stunners_weigh_stuns_less():
    import copy

    from bot.scoring import rate_player
    from tests.conftest import BASE_MATCH

    p = copy.deepcopy(BASE_MATCH["players"][1])
    p["stuns"], p["hero_id"] = 10.0, 41  # Faceless Void, 0.53 s/min normally
    _, comps, _, _ = rate_player(p, 3, 40, 30)
    assert next(c for c in comps if c.key == "impact").weight == 11  # 20 * 0.53
    p["hero_id"] = 26  # Lion: a real stunner keeps the full weight
    _, comps, _, _ = rate_player(p, 3, 40, 30)
    assert next(c for c in comps if c.key == "impact").weight == 20


VOID_GPM = [{"percentile": q, "value": v} for q, v in ((0.1, 341), (0.5, 539), (0.9, 718), (0.99, 856))]


def test_benchmarks_are_per_position(roles):
    from bot.role_factors import RATIO
    from bot.scoring import _farm, role_pct, with_role_benchmarks

    void = {"hero_id": 41, "gold_per_min": 500, "benchmarks": {"gold_per_min": {"raw": 500, "pct": 0.4}}}
    # A carry Void is compared with Voids in general (its usual role): about the same
    assert abs(role_pct(void, "gold_per_min", 1, {"gold_per_min": VOID_GPM}) - 0.4) < 0.05
    # An offlane Void with the same GPM did better than that, for an offlaner
    off = role_pct(void, "gold_per_min", 3, {"gold_per_min": VOID_GPM})
    assert off > 0.45 and RATIO[41]["gold_per_min"][2] < 1
    # A support Void with 500 GPM is rich for a support
    assert role_pct(void, "gold_per_min", 5, {"gold_per_min": VOID_GPM}) > 0.9
    # Without the curve, the shift is estimated the same way round
    assert role_pct(void, "gold_per_min", 3, None) > 0.4
    # Lion is usually a support: a mid Lion is judged against what mid Lions farm
    lion = {"hero_id": 26, "gold_per_min": 500, "benchmarks": {"gold_per_min": {"raw": 500, "pct": 0.8}}}
    assert role_pct(lion, "gold_per_min", 2, None) < 0.5
    # The text says what it's compared with
    p = with_role_benchmarks({**void, "xp_per_min": 600, "benchmarks": {**void["benchmarks"], "xp_per_min": {"raw": 600, "pct": 0.3}}}, 3, None)
    assert "for the hero at pos 3" in _farm(p, 3).stat
    assert with_role_benchmarks({**void, "hero_id": 99999}, 3, None)["benchmarks"]["gold_per_min"]["pct"] == 0.4

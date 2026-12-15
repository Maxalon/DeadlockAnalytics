import pytest

from app import jobs, scoring

APOLLO, VINDICTA = 7, 12


def players(match):
    return [jobs.player_row(match["match_id"], p) for p in match["players"]]


def test_reproduces_research_scores(match_payload, research_baselines):
    ps = {p["player_slot"]: p for p in players(match_payload[0])}
    # REPORT.md §5: Apollo 3.049, Vindicta 2.161
    assert scoring.score(ps[APOLLO], research_baselines) == pytest.approx(3.049, abs=0.002)
    assert scoring.score(ps[VINDICTA], research_baselines) == pytest.approx(2.161, abs=0.002)


def test_objective_damage_is_the_biggest_gap(match_payload, research_baselines):
    ps = {p["player_slot"]: p for p in players(match_payload[0])}
    a = {c.stat: c.contribution for c in scoring.components(ps[APOLLO], research_baselines)}
    v = {c.stat: c.contribution for c in scoring.components(ps[VINDICTA], research_baselines)}
    gaps = {s: a[s] - v[s] for s in a}
    assert max(gaps, key=gaps.get) == "objective_damage"
    assert gaps["objective_damage"] == pytest.approx(0.621, abs=0.002)


def test_predicted_ranks_match_valve(match_payload, research_baselines):
    m = match_payload[0]
    ps = players(m)
    scores = {p["player_slot"]: scoring.score(p, research_baselines) for p in ps}
    predicted = scoring.predict_ranks(ps, scores, jobs._team(m["winning_team"]))
    actual = {p["player_slot"]: p["mvp_rank"] for p in ps if p["mvp_rank"]}
    assert predicted == actual  # Apollo 1, Vindicta 2, Celeste 3


def test_missing_hero_baseline_gives_no_score(match_payload):
    p = players(match_payload[0])[0]
    assert scoring.score(p, {}) is None


def test_rank_rule_forces_a_loser_into_top_three():
    ps = [{"player_slot": i, "team": 0 if i < 6 else 1} for i in range(12)]
    scores = {i: 10 - i for i in range(12)}  # winners (team 0) hold the six best scores
    assert scoring.predict_ranks(ps, scores, winning_team=0) == {0: 1, 1: 2, 6: 3}


def test_rank_rule_mvp_must_be_a_winner():
    ps = [{"player_slot": i, "team": 0 if i < 6 else 1} for i in range(12)]
    scores = {i: (100 if i >= 6 else 0) - i for i in range(12)}  # losers outscore everyone
    ranks = scoring.predict_ranks(ps, scores, winning_team=0)
    assert ranks[0] == 1 and ranks[6] == 2 and ranks[7] == 3


def test_baseline_for_a_game_length_lies_on_the_line_between_the_buckets_around_it():
    curve = [(1200.0, 4.0, 2.0), (1800.0, 6.0, 3.0), (2400.0, 10.0, 4.0)]
    assert scoring._interpolate(curve, 1500) == pytest.approx((5.0, 2.5))
    assert scoring._interpolate(curve, 2400) == pytest.approx((10.0, 4.0))
    # shorter or longer than every bucket: the line of the outer two carries on
    assert scoring._interpolate(curve, 900) == pytest.approx((3.0, 1.5))
    assert scoring._interpolate(curve, 3000) == pytest.approx((14.0, 5.0))
    # far outside, a mean stops at zero and an SD at half the nearest bucket's
    assert scoring._interpolate(curve, 0) == pytest.approx((0.0, 1.0))
    assert scoring._interpolate([(1800.0, 6.0, 3.0)], 900) == (6.0, 3.0)


def test_length_adjusted_score_is_zero_for_an_average_game_of_that_length(match_payload):
    p = players(match_payload[0])[0]
    # a hero whose stats all grow in step with game length; this player is exactly average at 30 minutes
    curves = {}
    for stat in scoring.STATS:
        v = scoring.stat_value(p, stat)
        curves[(p["hero_id"], stat)] = [(1200.0, v * 2 / 3, max(v, 1.0)), (2400.0, v * 4 / 3, max(v, 1.0))]
    assert scoring.score(p, scoring.at_length(curves, 1800)) == pytest.approx(0)
    assert scoring.score(p, scoring.at_length(curves, 1200)) > 0.5  # the same totals in 20 minutes: well above
    assert scoring.score(p, scoring.at_length(curves, 2400)) < -0.5
    assert scoring.score(p, scoring.at_length({}, 1800)) is None

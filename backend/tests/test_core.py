import asyncio
from types import SimpleNamespace as B
from app.core import compute_scoreboard, bucket_for, score_points, RateLimiter, striker
from app.ai import numbers_grounded, match_key, commentary_ok, moderate

def ball(bat=0, extra=0, legal=True, wkt=False): return B(runs_bat=bat, extra_runs=extra, is_legal=legal, is_wicket=wkt)

def test_wide_is_not_a_legal_ball():
    s = compute_scoreboard([ball(), ball(extra=1, legal=False)])
    assert (s["runs"], s["overs"]) == (1, "0.1")

def test_noball_with_hit_and_wicket_on_last_ball():
    s = compute_scoreboard([ball(4, 1, False)] + [ball() for _ in range(5)] + [ball(wkt=True)])
    assert s["runs"] == 5 and s["wickets"] == 1 and s["overs"] == "1.0"

def test_run_rate():
    assert compute_scoreboard([ball(6)] * 6)["run_rate"] == 36.0 and compute_scoreboard([])["run_rate"] == 0.0

def test_buckets_and_points():
    assert [bucket_for(r) for r in (0, 5, 6, 10, 11)] == ["0-5", "0-5", "6-10", "6-10", "11+"]
    assert score_points("6-10", "6-10") == 10 and score_points("0-5", "6-10") == 3 and score_points("0-5", "11+") == 0

def test_rate_limiter():
    r = RateLimiter(5, 10)
    assert [r.allow("u", now=t) for t in (0, 1, 2, 3, 4, 5)] == [True] * 5 + [False]
    assert r.allow("u", now=10.5)

def test_number_guard():
    assert numbers_grounded("Kohli has 42 runs", '{"runs": 42}')
    assert not numbers_grounded("Kohli has 45 runs", '{"runs": 42}')

def test_question_routing():
    assert match_key("How many runs has Pant scored?") == "runs:pant"
    assert match_key("who took the last wicket?") == "last_wicket"
    assert match_key("how many runs in the first over?") is None
    assert match_key("capital of France") is None

def test_commentary_guard():
    d = {"batter": "Gill", "bowler": "Starc", "runs_bat": 1, "is_wicket": False}
    assert commentary_ok("Gill nudges a single off Starc.", d, "1")
    assert not commentary_ok("Gill smashes a six!", d, "1")
    assert not commentary_ok("Kohli takes a single.", d, "1")

def test_striker_skips_dismissed_batter():
    out = B(batter="a", runs_bat=0, is_wicket=True, is_legal=True)
    assert striker(["a", "b", "c"], [out]) == "c"

def test_moderation():
    for t in ("chutiya", "f u c k you", "go die"):
        assert asyncio.run(moderate(t)) is False
    assert asyncio.run(moderate("what a shot by Gill")) is True

def test_live_normalize():
    from app.live import normalize
    m = normalize({"id": "1", "name": "IND vs AUS", "matchStarted": True, "matchEnded": False,
                   "score": [{"inning": "India Inning 1", "r": 186, "w": 7, "o": 20}], "teams": ["India", "Australia"]})
    assert m["state"] == "live" and m["score"][0]["runs"] == 186

def test_roanuz_normalize_never_crashes():
    from app.live import normalize_roanuz
    m = normalize_roanuz({"key": "k", "name": "CSK vs MI", "status": "started", "start_at": 1711234567,
        "teams": {"a": {"name": "CSK"}, "b": {"name": "MI"}},
        "play": {"innings": {"a_1": {"score": {"runs": 120, "wickets": 2, "overs": [14, 2]}}}}})
    assert m["state"] == "live" and m["score"][0]["overs"] == "14.2" and m["teams"] == ["CSK", "MI"]
    assert normalize_roanuz({})["state"] == "upcoming"

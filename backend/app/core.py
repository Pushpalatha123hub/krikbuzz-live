"""Pure logic (no DB / network) so it is easy to unit test."""
import time
from collections import deque, defaultdict

BUCKETS = ["0-5", "6-10", "11+"]


def compute_scoreboard(balls):
    """Runs, wickets, overs (legal balls only) and run rate for a list of balls."""
    runs = sum(b.runs_bat + b.extra_runs for b in balls)
    wickets = sum(1 for b in balls if b.is_wicket)
    legal = sum(1 for b in balls if b.is_legal)
    return {"runs": runs, "wickets": wickets, "legal": legal, "overs": f"{legal // 6}.{legal % 6}",
            "run_rate": round(runs / (legal / 6), 2) if legal else 0.0}


def bucket_for(runs):
    return "0-5" if runs <= 5 else "6-10" if runs <= 10 else "11+"


def score_points(predicted, actual):
    """10 for the right bucket, 3 for the adjacent one, else 0."""
    d = abs(BUCKETS.index(predicted) - BUCKETS.index(actual))
    return 10 if d == 0 else 3 if d == 1 else 0


class RateLimiter:
    """Sliding window: `limit` events per `window` seconds per key."""
    def __init__(self, limit=5, window=10):
        self.limit, self.window, self.hits = limit, window, defaultdict(deque)

    def allow(self, key, now=None):
        now = time.monotonic() if now is None else now
        q = self.hits[key]
        while q and now - q[0] >= self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        return True


TEAMS = [{"name": "India", "players": ["Rohit", "Gill", "Kohli", "Iyer", "Pant", "Hardik", "Jadeja", "Axar", "Kuldeep", "Shami", "Bumrah"],
          "bowlers": ["Bumrah", "Shami", "Axar", "Kuldeep", "Jadeja"]},
         {"name": "Australia", "players": ["Head", "Warner", "Marsh", "Smith", "Maxwell", "Stoinis", "Carey", "Cummins", "Starc", "Zampa", "Hazlewood"],
          "bowlers": ["Starc", "Cummins", "Hazlewood", "Zampa", "Maxwell"]}]


def striker(players, balls):
    """Who faces the next ball, rebuilt from the innings so far (strike rotation and wickets)."""
    pair, end, nxt, legal = [players[0], players[1]], 0, 2, 0
    for b in balls:
        if b.is_wicket and b.batter in pair and nxt < len(players):
            pair[pair.index(b.batter)] = players[nxt]; nxt += 1
        if b.runs_bat % 2: end ^= 1
        if b.is_legal:
            legal += 1
            if legal % 6 == 0: end ^= 1
    return pair[end]

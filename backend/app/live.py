"""Real matches happening today. Supports two providers (set the env vars for ONE of them):
  Roanuz  (cricketapi.com):   ROANUZ_PROJECT_KEY + ROANUZ_API_KEY
  CricketData.org (CricAPI):  CRICKET_API_KEY
Score-level data, cached in memory, so every fan is served from the cache and API quota is saved."""
import os, asyncio, time, datetime as dt, httpx

RZ_PROJECT, RZ_KEY = os.getenv("ROANUZ_PROJECT_KEY"), os.getenv("ROANUZ_API_KEY")
KEY = os.getenv("CRICKET_API_KEY")
PROVIDER = "roanuz" if (RZ_PROJECT and RZ_KEY) else "cricapi" if KEY else None
ENABLED = PROVIDER is not None
EVERY = int(os.getenv("LIVE_POLL_SECONDS", "120" if PROVIDER == "roanuz" else "900"))
cache = {"updated_at": None, "matches": [], "error": None, "raw_sample": None}
_token = {"value": None, "expires": 0}
ORDER = {"live": 0, "upcoming": 1, "completed": 2}


# ---------- CricketData.org ----------
def normalize(m):
    started, ended = bool(m.get("matchStarted")), bool(m.get("matchEnded"))
    return {"id": m.get("id"), "name": m.get("name"), "type": m.get("matchType"), "venue": m.get("venue"),
            "status_text": m.get("status"), "start": m.get("dateTimeGMT"), "teams": m.get("teams") or [],
            "state": "live" if started and not ended else "completed" if ended else "upcoming",
            "score": [{"inning": s.get("inning"), "runs": s.get("r"), "wickets": s.get("w"), "overs": s.get("o")}
                      for s in (m.get("score") or [])]}


# ---------- Roanuz (written defensively: unknown fields are skipped, never crash) ----------
def _overs(o):
    return f"{o[0]}.{o[1]}" if isinstance(o, (list, tuple)) and len(o) == 2 else o


def normalize_roanuz(m):
    teams = m.get("teams") or {}
    names = {k: (v or {}).get("name") or (v or {}).get("code") for k, v in teams.items()}
    status = (m.get("status") or "").lower()
    state = "live" if status in ("started", "live") else "completed" if status == "completed" else "upcoming"
    play = m.get("play") or {}
    score = []
    for k, inn in (play.get("innings") or {}).items():
        sc = (inn or {}).get("score") or inn or {}
        side = k.split("_")[0]
        score.append({"inning": f"{names.get(side) or side} innings", "runs": sc.get("runs"),
                      "wickets": sc.get("wickets"), "overs": _overs(sc.get("overs"))})
    venue = m.get("venue")
    start = m.get("start_at")
    return {"id": m.get("key"), "name": m.get("name") or " vs ".join(n for n in names.values() if n),
            "type": m.get("format"), "venue": venue.get("name") if isinstance(venue, dict) else venue,
            "status_text": (play.get("result") or {}).get("msg") or m.get("status_note") or status.replace("_", " "),
            "start": dt.datetime.utcfromtimestamp(start).isoformat() if isinstance(start, (int, float)) else None,
            "teams": [n for n in names.values() if n], "state": state, "score": score}


async def _roanuz_token(c):
    if _token["value"] and _token["expires"] - time.time() > 300:
        return _token["value"]
    r = await c.post(f"https://api.sports.roanuz.com/v5/core/{RZ_PROJECT}/auth/", json={"api_key": RZ_KEY})
    d = r.json()
    if "data" not in d or "token" not in (d["data"] or {}):
        raise RuntimeError(d.get("error", {}).get("msg") or f"Roanuz rejected the keys (HTTP {r.status_code})")
    _token.update(value=d["data"]["token"], expires=float(d["data"].get("expires") or 0))
    return _token["value"]


async def poll_once():
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            if PROVIDER == "roanuz":
                tok = await _roanuz_token(c)
                r = await c.get(f"https://api.sports.roanuz.com/v5/cricket/{RZ_PROJECT}/featured-matches-2/",
                                headers={"rs-token": tok})
                d = r.json()
                if r.status_code != 200 or "data" not in d:
                    cache["error"] = (d.get("error") or {}).get("msg") or f"Roanuz error (HTTP {r.status_code})"; return
                raw = list(((d["data"] or {}).get("matches") or {}).values())
                cache["raw_sample"] = raw[0] if raw else None
                ms = [normalize_roanuz(m) for m in raw]
            else:
                r = await c.get("https://api.cricapi.com/v1/currentMatches", params={"apikey": KEY, "offset": 0})
                d = r.json()
                if d.get("status") != "success":
                    cache["error"] = d.get("reason") or "The cricket API returned an error"; return
                raw = d.get("data") or []
                cache["raw_sample"] = raw[0] if raw else None
                ms = [normalize(m) for m in raw]
        cache.update(matches=sorted(ms, key=lambda m: ORDER[m["state"]])[:12], error=None, updated_at=time.time())
    except Exception as e:
        cache["error"] = f"Could not fetch matches: {e}" if isinstance(e, RuntimeError) else f"Could not reach the cricket API: {type(e).__name__}"


async def loop():
    while True:
        await poll_once()
        await asyncio.sleep(EVERY)

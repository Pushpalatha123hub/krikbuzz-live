import asyncio
from fastapi.testclient import TestClient
from app.main import app

def test_contract():
    with TestClient(app) as c:
        assert c.get("/api/health").json() == {"status": "ok"}
        r = c.post("/api/auth/signup", json={"email": "a@x.com", "password": "secret1", "name": "Asha", "role": "admin"})
        assert r.status_code == 200 and r.json()["user"]["role"] == "fan"      # role cannot be injected
        fan = {"Authorization": "Bearer " + r.json()["token"]}
        assert c.post("/api/auth/login", json={"email": "a@x.com", "password": "bad"}).status_code == 401
        assert c.post("/api/matches/demo/simulate", headers=fan).status_code == 403
        adm = c.post("/api/auth/login", json={"email": "admin@krikbuzz.com", "password": "admin123"}).json()["token"]
        adm = {"Authorization": "Bearer " + adm}
        got = c.post("/api/matches/demo/simulate", headers=adm, json={"count": 8}).json()["balls"]
        assert [b["seq"] for b in got] == list(range(1, 9))
        assert [b["seq"] for b in c.get("/api/matches/demo/balls?since=5").json()["balls"]] == [6, 7, 8]
        # predictions: over 2 is next, over 1 is locked, no duplicates
        assert c.post("/api/matches/demo/predictions", headers=fan, json={"innings": 1, "over": 1, "bucket": "0-5"}).status_code == 409
        ok = {"innings": 1, "over": 3, "bucket": "6-10"}
        nxt = c.get("/api/matches/demo/state").json()["next"]
        body = {"innings": nxt["innings"], "over": nxt["over"], "bucket": "6-10"}
        assert c.post("/api/matches/demo/predictions", headers=fan, json=body).status_code == 201
        assert c.post("/api/matches/demo/predictions", headers=fan, json=body).status_code == 409
        assert c.post("/api/matches/demo/predictions", headers=fan, json={**body, "bucket": "99"}).status_code == 400
        # chat: moderation 422, ok 201
        assert c.post("/api/matches/demo/chat", headers=fan, json={"text": "you stupid bitch"}).status_code == 422
        assert c.post("/api/matches/demo/chat", headers=fan, json={"text": "what a shot!"}).status_code == 201
        a = c.post("/api/matches/demo/ask", headers=fan, json={"question": "who is the top scorer?"}).json()["answer"]
        assert a and c.post("/api/matches/demo/ask", headers=fan, json={"question": "who will win?"}).json()["answer"].startswith("I can't")
        # websocket replay: reconnect with since=5 gets 6,7,8 in order
        with c.websocket_connect("/ws?matchId=demo&since=5") as ws:
            assert [ws.receive_json()["seq"] for _ in range(3)] == [6, 7, 8]

def test_live_endpoint_without_key():
    with TestClient(app) as c:
        d = c.get("/api/live").json()
        assert d["configured"] is False and d["matches"] == []

def test_innings_runs_its_full_overs():
    with TestClient(app) as c:
        token = c.post("/api/auth/login", json={"email": "admin@krikbuzz.com", "password": "admin123"}).json()["token"]
        for _ in range(12):
            c.post("/api/matches/demo/simulate", headers={"Authorization": "Bearer " + token}, json={"count": 12})
        balls = c.get("/api/matches/demo/balls").json()["balls"]
        first = [b for b in balls if b["cycle"] == 1 and b["innings"] == 1]
        assert sum(b["is_legal"] for b in first) == 30 or sum(b["is_wicket"] for b in first) == 10

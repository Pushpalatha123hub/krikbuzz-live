"""Krikbuzz Live API: auth, matches, WebSocket hub, simulator, predictions, chat, AI."""
import asyncio, os, random, secrets, time
from contextlib import asynccontextmanager
from typing import Optional
import bcrypt, jwt
from fastapi import FastAPI, Depends, HTTPException, WebSocket, WebSocketDisconnect, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import func, desc
from sqlalchemy.exc import IntegrityError
from .db import Base, engine, Session, User, Match, Ball, Prediction, Chat
from .core import compute_scoreboard, bucket_for, score_points, RateLimiter, BUCKETS, TEAMS, striker
from . import ai, live

SECRET = os.getenv("JWT_SECRET") or secrets.token_hex(32)   # unset: logins reset on restart
MID = "demo"
MAX_OVERS = int(os.getenv("MAX_OVERS", "5"))
DELAY = float(os.getenv("BALL_DELAY", "2.8"))   # contract: at least 1 ball / 3s
WICKETS = ["bowled", "caught", "lbw", "run out", "stumped"]


# ---------------- Hub: one queue per connection, so a slow fan never delays others ----------------
class Hub:
    def __init__(self): self.rooms = {}
    def subscribe(self, mid):
        q = asyncio.Queue(maxsize=1000); self.rooms.setdefault(mid, set()).add(q); return q
    def unsubscribe(self, mid, q): self.rooms.get(mid, set()).discard(q)
    def publish(self, mid, msg):
        for q in list(self.rooms.get(mid, ())):
            try: q.put_nowait(msg)
            except asyncio.QueueFull:   # too slow: disconnect, the client reconnects and replays
                while not q.empty(): q.get_nowait()
                q.put_nowait(None)
hub = Hub()


# ---------------- Auth ----------------
def make_token(u):
    return jwt.encode({"sub": str(u.id), "exp": int(time.time()) + 7 * 86400}, SECRET, "HS256")

def current_user(authorization: str = Header(None)):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing bearer token")
    try: uid = int(jwt.decode(authorization[7:], SECRET, algorithms=["HS256"])["sub"])
    except Exception: raise HTTPException(401, "Invalid or expired token")
    with Session() as db: u = db.get(User, uid)
    if not u: raise HTTPException(401, "Unknown user")
    return u   # role is read from the DB, never trusted from the client

def admin_user(u: User = Depends(current_user)):
    if u.role != "admin": raise HTTPException(403, "Admin only")
    return u

def hash_pw(p): return bcrypt.hashpw(p.encode(), bcrypt.gensalt()).decode()
def check_pw(p, h): return bcrypt.checkpw(p.encode(), h.encode())


# ---------------- Match logic ----------------
def upcoming(db):
    """Which (cycle, innings, over) is the next over that hasn't started."""
    last = db.query(Ball).filter(Ball.match_id == MID).order_by(Ball.seq.desc()).first()
    if not last: return {"cycle": 1, "innings": 1, "over": 1}
    sc = compute_scoreboard(db.query(Ball).filter(Ball.match_id == MID, Ball.cycle == last.cycle,
                                                  Ball.innings == last.innings).all())
    if sc["legal"] >= MAX_OVERS * 6 or sc["wickets"] >= 10:
        return ({"cycle": last.cycle, "innings": 2, "over": 1} if last.innings == 1
                else {"cycle": last.cycle + 1, "innings": 1, "over": 1})
    return {"cycle": last.cycle, "innings": last.innings, "over": last.over_no + 1}

def next_slot(db):
    """The next over fans can predict. During an innings' last over that is the next innings."""
    n = upcoming(db)
    if n["over"] <= MAX_OVERS: return n
    return ({"cycle": n["cycle"], "innings": 2, "over": 1} if n["innings"] == 1
            else {"cycle": n["cycle"] + 1, "innings": 1, "over": 1})

def make_ball(seq, cycle, inn, balls):
    legal = sum(b.is_legal for b in balls)
    over = legal // 6 + 1
    kind = random.choices(["0", "1", "2", "3", "4", "6", "wd", "nb", "W"], [34, 26, 8, 1, 12, 6, 6, 2, 5])[0]
    f = dict(extra_type=None, extra_runs=0, runs_bat=0, is_legal=True, is_wicket=False, wicket_type=None)
    if kind == "wd": f.update(extra_type="wide", extra_runs=1, is_legal=False)
    elif kind == "nb": f.update(extra_type="noball", extra_runs=1, is_legal=False, runs_bat=random.choice([0, 0, 1, 4]))
    elif kind == "W": f.update(is_wicket=True, wicket_type=random.choice(WICKETS))
    else: f.update(runs_bat=int(kind))
    return Ball(match_id=MID, seq=seq, cycle=cycle, innings=inn, over_no=over,
                ball_in_over=legal % 6 + (1 if f["is_legal"] else 0),
                batter=striker(TEAMS[inn - 1]["players"], balls),
                bowler=TEAMS[2 - inn]["bowlers"][(over - 1) % 5], **f)

BOWL_LOCK = asyncio.Lock()

async def bowl():
    async with BOWL_LOCK:
        with Session() as db:
            slot = upcoming(db); cycle, inn = slot["cycle"], slot["innings"]
            balls = db.query(Ball).filter(Ball.match_id == MID, Ball.cycle == cycle, Ball.innings == inn).order_by(Ball.seq).all()
            seq = (db.query(func.max(Ball.seq)).filter(Ball.match_id == MID).scalar() or 0) + 1
            b = make_ball(seq, cycle, inn, balls)
            db.add(b); db.commit()
            over_done = b.is_legal and sum(x.is_legal for x in balls) + 1 == (b.over_no * 6)
            all_out = sum(x.is_wicket for x in balls) + b.is_wicket >= 10
            over_done = over_done or all_out
            if over_done: score_over(db, cycle, inn, b.over_no)
            if all_out:   # void picks for overs that will never be bowled
                db.query(Prediction).filter(Prediction.match_id == MID, Prediction.cycle == cycle,
                                            Prediction.innings == inn, Prediction.over_no > b.over_no).delete()
                db.commit()
            msg = b.to_dict(); msg["next"] = next_slot(db)
        hub.publish(MID, msg)                          # 1) fan out immediately, no AI wait
        asyncio.create_task(add_commentary(msg["seq"]))  # 2) AI line arrives later
        if over_done: hub.publish(MID, {"type": "leaderboard"})
        return msg

def score_over(db, cycle, inn, over):
    runs = sum((x.runs_bat or 0) + (x.extra_runs or 0) for x in db.query(Ball).filter(
        Ball.match_id == MID, Ball.cycle == cycle, Ball.innings == inn, Ball.over_no == over))
    actual = bucket_for(runs)
    for p in db.query(Prediction).filter_by(match_id=MID, cycle=cycle, innings=inn, over_no=over, scored=False):
        p.points = score_points(p.bucket, actual); p.scored = True   # scored=True => never scored twice
    db.commit()

async def add_commentary(seq):
    try:
        with Session() as db: d = db.query(Ball).filter_by(match_id=MID, seq=seq).one().to_dict()
        text = await ai.commentary(d)
        with Session() as db:
            db.query(Ball).filter_by(match_id=MID, seq=seq).update({"commentary": text}); db.commit()
        hub.publish(MID, {"type": "commentary", "seq": seq, "text": text})
    except Exception as e: print("commentary error", e)

async def sim_loop():
    while True:
        try: await bowl()
        except Exception as e: print("simulator error", e)
        await asyncio.sleep(DELAY)

@asynccontextmanager
async def lifespan(app):
    Base.metadata.create_all(engine)
    with Session() as db:
        if not db.get(Match, MID): db.add(Match(id=MID, team_a="India", team_b="Australia")); db.commit()
        email = os.getenv("ADMIN_EMAIL", "admin@krikbuzz.com")
        password = os.getenv("ADMIN_PASSWORD")
        if not password:
            print("ADMIN_PASSWORD not set: no admin account created")
        elif not db.query(User).filter_by(email=email).first():
            db.add(User(email=email, name="Admin", role="admin", password_hash=hash_pw(password))); db.commit()
    task = asyncio.create_task(sim_loop()) if os.getenv("SIMULATOR", "on") == "on" else None
    ltask = asyncio.create_task(live.loop()) if live.ENABLED else None
    yield
    for t in (task, ltask):
        if t: t.cancel()

app = FastAPI(title="Krikbuzz Live", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ---------------- REST ----------------
class Cred(BaseModel):
    email: str = Field(min_length=3, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=6, max_length=100)
class Signup(Cred):
    name: str = Field(min_length=1, max_length=80)
class Login(BaseModel):
    email: str; password: str

@app.get("/api/health")
def health(): return {"status": "ok"}

@app.post("/api/auth/signup")
async def signup(b: Signup):
    h = await asyncio.to_thread(hash_pw, b.password)
    with Session() as db:
        u = User(email=b.email.lower(), name=b.name.strip(), password_hash=h, role="fan")  # role never from client
        db.add(u)
        try: db.commit()
        except IntegrityError: raise HTTPException(409, "Email already registered")
        return {"token": make_token(u), "user": u.public()}

@app.post("/api/auth/login")
async def login(b: Login):
    with Session() as db: u = db.query(User).filter_by(email=b.email.lower()).first()
    if not u or not await asyncio.to_thread(check_pw, b.password, u.password_hash):
        raise HTTPException(401, "Wrong email or password")
    return {"token": make_token(u), "user": u.public()}

def score_of(db, cycle, inn):
    s = compute_scoreboard(db.query(Ball).filter(Ball.match_id == MID, Ball.cycle == cycle, Ball.innings == inn).all())
    return {"cycle": cycle, "innings": inn, **s}

def need_match(db, mid):
    if not db.get(Match, mid): raise HTTPException(404, "Match not found")

@app.get("/api/matches")
def matches():
    with Session() as db:
        out = []
        for m in db.query(Match):
            last = db.query(Ball).filter(Ball.match_id == m.id).order_by(Ball.seq.desc()).first()
            out.append({"id": m.id, "team_a": m.team_a, "team_b": m.team_b, "status": m.status,
                        "score": score_of(db, last.cycle, last.innings) if last else None})
        return {"matches": out}

@app.get("/api/matches/{mid}/balls")
def balls_since(mid: str, since: int = 0):
    with Session() as db:
        need_match(db, mid)
        rows = db.query(Ball).filter(Ball.match_id == mid, Ball.seq > since).order_by(Ball.seq).all()
        return {"balls": [b.to_dict() for b in rows]}

@app.get("/api/matches/{mid}/state")
def state(mid: str):
    with Session() as db:
        need_match(db, mid)
        recent = db.query(Ball).filter(Ball.match_id == mid).order_by(Ball.seq.desc()).limit(36).all()
        last = recent[0] if recent else None
        return {"balls": [b.to_dict() for b in reversed(recent)], "last_seq": last.seq if last else 0,
                "score": score_of(db, last.cycle, last.innings) if last else
                {"cycle": 0, "innings": 0, "runs": 0, "wickets": 0, "legal": 0, "overs": "0.0", "run_rate": 0},
                "next": next_slot(db), "max_overs": MAX_OVERS}

class SimBody(BaseModel):
    count: int = Field(1, ge=1, le=12)

@app.post("/api/matches/{mid}/simulate")
async def simulate(mid: str, body: Optional[SimBody] = None, _: User = Depends(admin_user)):
    if mid != MID: raise HTTPException(404, "Only the demo match can be simulated")
    return {"balls": [await bowl() for _ in range(body.count if body else 1)]}

class Pred(BaseModel):
    innings: int; over: int; bucket: str

@app.post("/api/matches/{mid}/predictions", status_code=201)
async def predict(mid: str, p: Pred, u: User = Depends(current_user)):
    if p.bucket not in BUCKETS: raise HTTPException(400, "bucket must be 0-5, 6-10 or 11+")
    with Session() as db:
        need_match(db, mid)
        slot = next_slot(db)
        started = db.query(Ball).filter(Ball.match_id == mid, Ball.cycle == slot["cycle"], Ball.innings == p.innings,
                                        Ball.over_no == p.over).first()
        if started: raise HTTPException(409, "That over has started: predictions are locked")
        if (p.innings, p.over) != (slot["innings"], slot["over"]):
            raise HTTPException(400, f"You can only predict the next over: innings {slot['innings']}, over {slot['over']}")
        row = Prediction(user_id=u.id, match_id=mid, cycle=slot["cycle"], innings=p.innings, over_no=p.over, bucket=p.bucket)
        db.add(row)
        try: db.commit()
        except IntegrityError: raise HTTPException(409, "You already predicted this over")
        return {"id": row.id, "innings": p.innings, "over": p.over, "bucket": p.bucket}

@app.get("/api/matches/{mid}/predictions/me")
def my_predictions(mid: str, u: User = Depends(current_user)):
    with Session() as db:
        rows = db.query(Prediction).filter_by(match_id=mid, user_id=u.id).order_by(Prediction.id.desc()).limit(8).all()
        return {"predictions": [{"cycle": r.cycle, "innings": r.innings, "over": r.over_no, "bucket": r.bucket,
                                 "points": r.points, "scored": r.scored} for r in rows]}

@app.get("/api/matches/{mid}/leaderboard")
def leaderboard(mid: str):
    with Session() as db:
        need_match(db, mid)
        pts = func.coalesce(func.sum(Prediction.points), 0)
        rows = (db.query(User.name, pts, func.count(Prediction.id)).join(Prediction, Prediction.user_id == User.id)
                .filter(Prediction.match_id == mid).group_by(User.id, User.name).order_by(desc(pts)).limit(20).all())
        return {"leaderboard": [{"rank": i + 1, "name": n, "points": int(p), "predictions": c} for i, (n, p, c) in enumerate(rows)]}

limiter = RateLimiter(5, 10)   # move to Redis if you run >1 instance
ask_limiter = RateLimiter(5, 10)
class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=300)

@app.post("/api/matches/{mid}/chat", status_code=201)
async def chat(mid: str, b: ChatIn, u: User = Depends(current_user)):
    text = b.text.strip()
    if not text: raise HTTPException(400, "Message is empty")
    if not limiter.allow(u.id): raise HTTPException(429, "Slow down: max 5 messages per 10 seconds")
    if not await ai.moderate(text): raise HTTPException(422, "Message blocked by moderation")
    with Session() as db:
        need_match(db, mid)
        m = Chat(match_id=mid, user_id=u.id, user_name=u.name, text=text); db.add(m); db.commit()
        d = m.to_dict()
    hub.publish(mid, d)
    return d

@app.get("/api/matches/{mid}/chat")
def chat_history(mid: str):
    with Session() as db:
        rows = db.query(Chat).filter_by(match_id=mid).order_by(Chat.id.desc()).limit(40).all()
        return {"messages": [r.to_dict() for r in reversed(rows)]}

class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=300)

@app.post("/api/matches/{mid}/ask")
async def ask(mid: str, b: AskIn, u: User = Depends(current_user)):
    if not ask_limiter.allow(u.id): raise HTTPException(429, "Slow down: max 5 questions per 10 seconds")
    with Session() as db:
        need_match(db, mid)
        last = db.query(Ball).filter(Ball.match_id == mid).order_by(Ball.seq.desc()).first()
        balls = db.query(Ball).filter(Ball.match_id == mid, Ball.cycle == last.cycle).order_by(Ball.seq).all() if last else []
    return {"answer": await ai.ask(b.question, balls)}


# ---------------- WebSocket: replay missed balls, then live ----------------
@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket, matchId: str = MID, since: int = 0):
    await ws.accept()
    q = hub.subscribe(matchId)            # 1) start buffering live events FIRST
    try:
        last = since
        while True:                       # 2) replay everything missed, in pages, in order
            with Session() as db:
                page = [b.to_dict() for b in db.query(Ball).filter(Ball.match_id == matchId, Ball.seq > last)
                        .order_by(Ball.seq).limit(1000)]
            for b in page:
                await ws.send_json(b); last = b["seq"]
            if len(page) < 1000: break
        while True:                       # 4) then live, skipping anything already sent
            m = await q.get()
            if m is None:
                await ws.close(); break
            if m["type"] == "ball":
                if m["seq"] <= last: continue
                last = m["seq"]
            await ws.send_json(m)
    except (WebSocketDisconnect, RuntimeError): pass
    finally: hub.unsubscribe(matchId, q)


@app.get("/api/live")
def live_today(debug: int = 0):
    return {"configured": live.ENABLED, "provider": live.PROVIDER, **({"raw_sample": live.cache["raw_sample"]} if debug else {}), "updated_at": live.cache["updated_at"], "error": live.cache["error"],
            "poll_seconds": live.EVERY, "matches": live.cache["matches"]}


# ---------------- Serve the built React app (single-service deploy) ----------------
from pathlib import Path
from fastapi.staticfiles import StaticFiles
_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _dist.exists():
    app.mount("/", StaticFiles(directory=_dist, html=True), name="web")

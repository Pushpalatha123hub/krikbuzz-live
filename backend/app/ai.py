"""All AI features. Every one has a non-AI fallback so the app never breaks."""
import os, re, json, httpx
from .core import compute_scoreboard, TEAMS

KEY = os.getenv("GROQ_API_KEY")
MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
REFUSAL = "I can't answer that from the match data."
BAD = re.compile(r"\b(fuck\w*|shit\w*|bitch\w*|asshole|bastard|cunt|slut|whore|nigger|faggot|retard|"
                 r"kill you|kill yourself|rape you|die in a fire|go die|kys|chutiy\w*|madarchod|"
                 r"b(?:eh|h)?enchod|bhosdi\w*|gandu|harami|lanja\w*)\b", re.I)


async def llm(system, user, timeout=4, max_tokens=300):
    if not KEY:
        return None
    body = {"model": MODEL, "temperature": 0.2, "max_completion_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if "gpt-oss" in MODEL:
        body["reasoning_effort"] = "low"
    try:
        async with httpx.AsyncClient(timeout=timeout) as c:
            r = await c.post("https://api.groq.com/openai/v1/chat/completions",
                             headers={"Authorization": f"Bearer {KEY}"}, json=body)
            r.raise_for_status()
            return (r.json()["choices"][0]["message"]["content"] or "").strip() or None
    except Exception as e:
        print("LLM error:", e)   # visible in logs instead of failing silently
        return None


# ---------- (a) commentary: sees ONLY this ball's data ----------
def template_commentary(d):
    who, bw = d["batter"], d["bowler"]
    if d["is_wicket"]: return f"OUT! {bw} gets {who}, {d['wicket_type']}."
    if d["extra_type"] == "wide": return f"Wide from {bw}, an extra run."
    if d["extra_type"] == "noball": return f"No-ball from {bw}! {d['runs_bat']} off the bat."
    r = d["runs_bat"]
    return {0: f"Dot ball. {who} defends {bw}.", 4: f"FOUR! {who} finds the boundary.",
            6: f"SIX! {who} sends it into the stands!"}.get(r, f"{who} takes {r} run{'s' if r != 1 else ''}.")


async def commentary(d):
    facts = (f"Over {d['over_no']}. Bowler: {d['bowler']}. Batter: {d['batter']}. Runs off bat: {d['runs_bat']}. "
             f"Extra: {d['extra_type'] or 'none'} ({d['extra_runs']} runs). "
             f"Wicket: {d['wicket_type'] if d['is_wicket'] else 'no'}.")
    out = await llm("You are a cricket commentator. Write ONE line (max 20 words) about this single delivery. "
                    "Use ONLY the facts given. Do not add names, stats, scores or numbers that are not given.",
                    facts, timeout=4)
    line = out.split("\n")[0] if out else ""
    return line if line and commentary_ok(line, d, facts) else template_commentary(d)


def numbers_grounded(answer, facts_text):
    """Every digit number in the answer must appear in the facts."""
    num = r"\d+(?:\.\d+)?"
    return set(re.findall(num, answer)) <= set(re.findall(num, facts_text))


def commentary_ok(line, d, facts):
    """Reject a line with a wrong number, another player's name or a false boundary/wicket claim."""
    low = line.lower()
    others = {p for t in TEAMS for p in t["players"]} - {d["batter"], d["bowler"]}
    if not numbers_grounded(line, facts) or any(re.search(rf"\b{p.lower()}\b", low) for p in others):
        return False
    if re.search(r"\b(four|boundary)\b", low) and d["runs_bat"] != 4: return False
    if re.search(r"\bsix\b", low) and d["runs_bat"] != 6: return False
    if re.search(r"\b(out|wicket|bowled him)\b", low) and not d["is_wicket"]: return False
    return not re.search(r"\b(fifty|century|hundred|hat-?trick)\b", low)


# ---------- (b) Ask the match: code writes every answer, the LLM may only choose which one ----------
def answers(balls):
    out, inns = {}, sorted({b.innings for b in balls})
    if not inns:
        return out
    score = []
    for i in inns:
        s = compute_scoreboard([b for b in balls if b.innings == i])
        score.append(f"{TEAMS[i - 1]['name']}: {s['runs']}/{s['wickets']} in {s['overs']} overs, run rate {s['run_rate']}.")
    out["score"] = " ".join(score)
    runs, fours, sixes, wkts = {}, {}, {}, {}
    for b in balls:
        runs[b.batter] = runs.get(b.batter, 0) + (b.runs_bat or 0)
        fours[b.batter] = fours.get(b.batter, 0) + (b.runs_bat == 4)
        sixes[b.batter] = sixes.get(b.batter, 0) + (b.runs_bat == 6)
        if b.is_wicket and b.wicket_type != "run out":
            wkts[b.bowler] = wkts.get(b.bowler, 0) + 1
    for t in TEAMS:
        for p in t["players"]:
            k = p.lower()
            out[f"runs:{k}"] = f"{p} has {runs[p]} runs." if p in runs else f"{p} has not faced a ball yet."
            out[f"fours:{k}"] = f"{p} has hit {fours.get(p, 0)} fours."
            out[f"sixes:{k}"] = f"{p} has hit {sixes.get(p, 0)} sixes."
            out[f"wickets:{k}"] = f"{p} has {wkts.get(p, 0)} wickets."
    best = max(runs.values())
    out["top_scorer"] = f"Top scorer: {', '.join(n for n, r in runs.items() if r == best)} with {best} runs."
    out["wickets"] = "Bowlers' wickets: " + ", ".join(f"{n} {w}" for n, w in wkts.items()) + "." if wkts else "No bowler has a wicket yet."
    out["fours"] = f"There have been {sum(fours.values())} fours."
    out["sixes"] = f"There have been {sum(sixes.values())} sixes."
    out["wides"] = f"There have been {sum(b.extra_type == 'wide' for b in balls)} wides."
    w = [b for b in balls if b.is_wicket]
    out["last_wicket"] = (f"Last wicket: {w[-1].batter}, {w[-1].wicket_type}" +
                          ("." if w[-1].wicket_type == "run out" else f", bowled by {w[-1].bowler}.")) if w else "No wickets yet."
    done = {}
    for b in balls:
        done.setdefault((b.innings, b.over_no), []).append(b)
    complete = [k for k, v in done.items() if sum(x.is_legal for x in v) == 6]
    if complete:
        i, o = complete[-1]
        total = sum(x.runs_bat + x.extra_runs for x in done[(i, o)])
        out["last_over"] = f"The last completed over (innings {i}, over {o}) went for {total} runs."
    return out


def match_key(q):
    """Keyword routing. Returns None when unsure."""
    q = q.lower().strip(" ?.!")
    who = [p.lower() for t in TEAMS for p in t["players"] if re.search(rf"\b{p.lower()}\b", q)]
    stat = "wickets" if "wicket" in q else "sixes" if re.search(r"\bsix", q) else "fours" if re.search(r"\bfours?\b|boundar", q) else None
    narrow = re.search(r"\b(first|second|third|fourth|fifth|over \d|powerplay|innings)\b", q)
    if narrow:
        return None
    if who:
        if len(who) > 1 or re.search(r"\b(over|ball|out)\b", q): return None
        return f"{stat}:{who[0]}" if stat else f"runs:{who[0]}" if re.search(r"run|score", q) else None
    if re.search(r"last over|previous over", q): return "last_over"
    if re.search(r"last wicket", q): return "last_wicket"
    if re.search(r"top.?scor|most runs|highest scor", q): return "top_scorer"
    if stat: return stat
    if re.search(r"\bwides?\b", q): return "wides"
    if re.search(r"^(what('s| is) )?(the )?(current )?(score|run rate)( now)?$", q): return "score"
    return None


async def ask(question, balls):
    facts = answers(balls)
    if re.search(r"will|predict|tomorrow|next match|weather|salary|age of", question.lower()):
        return REFUSAL
    key = match_key(question)
    if key is None and facts:
        key = await llm("Pick the ONE key that answers the cricket question exactly. Keys are score, top_scorer, wickets, "
                        "fours, sixes, wides, last_wicket, last_over, or runs:, fours:, sixes:, wickets: followed by a "
                        "lowercase player name. If none answers it exactly, reply NONE. Reply with the key only.",
                        question, timeout=6)
    return facts.get((key or "").strip().lower(), REFUSAL)


async def moderate(text):
    """True = allowed. Fast keyword check first, then LLM; fails open if LLM is down."""
    joined = re.sub(r"\b(\w)[\s.*_-]+(?=\w\b)", r"\1", text)   # catches "f u c k"
    if BAD.search(text) or BAD.search(joined): return False
    r = await llm("You moderate a cricket fan chat. Reply with exactly one word: BLOCK if the message has abuse, "
                  "hate speech, slurs, harassment or threats; otherwise ALLOW.", text, timeout=3)
    return not (r and r.strip().upper().startswith("BLOCK"))


async def innings_summary(balls):
    f = str(answers(balls))
    out = await llm("Give exactly 3 short bullet highlights of this innings. Use ONLY the FACTS.", f, timeout=6, max_tokens=500)
    return out if out and numbers_grounded(out, f) else None

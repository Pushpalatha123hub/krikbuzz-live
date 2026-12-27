"""50 fake fans: python scripts/load_test.py wss://your-app/ws?matchId=demo  (needs `pip install websockets`)"""
import asyncio, json, sys, datetime as dt, websockets
URL = sys.argv[1] if len(sys.argv) > 1 else "ws://localhost:8000/ws?matchId=demo"
N, lat = 50, []
async def fan(i):
    start = dt.datetime.utcnow()
    async with websockets.connect(URL) as ws:
        async for raw in ws:
            m = json.loads(raw)
            if m["type"] == "ball":
                sent = dt.datetime.fromisoformat(m["created_at"].rstrip("Z"))
                if sent >= start:   # ignore replayed history
                    lat.append((dt.datetime.utcnow() - sent).total_seconds())
async def main():
    t = [asyncio.create_task(fan(i)) for i in range(N)]
    await asyncio.sleep(20)
    for x in t: x.cancel()
    print(f"{len(lat)} deliveries, max latency {max(lat):.3f}s, avg {sum(lat)/len(lat):.3f}s (clock skew affects remote runs)")
if __name__ == "__main__":
    asyncio.run(main())

from contextlib import asynccontextmanager
import asyncpg
import os, random
import asyncio
import redis.asyncio as redis
from fastapi import FastAPI, HTTPException, Response
from dotenv import load_dotenv
import json
from decimal import Decimal
from pydantic import BaseModel

load_dotenv()

MODE = os.getenv("CACHE_MODE", "aside") # none | ttl | aside | writethrough
BASE_TTL = int(os.getenv("BASE_TTL", "60"))
JITTER = os.getenv("JITTER", "1") == "1"

#0 by default: no fake delay.
DB_LATENCY_MS = int(os.getenv("DB_LATENCY_MS", "0"))

stats = {"hits": 0, "neg_hits": 0, "misses": 0, "db_reads": 0}

#Negative cache periode
NEG_TTL = int(os.getenv("NEG_TTL", "15"))
NEG = "__none__"

def ttl():
    return BASE_TTL + (random.randint(0,BASE_TTL//10) if JITTER else 0 )

@asynccontextmanager
async def lifespan(app):

    app.state.pool = await asyncpg.create_pool(f"postgresql://aymane:{os.environ['POSTGRES_PASSWORD']}@localhost:5432/shop", min_size=2, max_size=10)

    app.state.r = redis.Redis(host="localhost", port=6379, decode_responses=True)

    yield

    await app.state.pool.close()

    await app.state.r.aclose()


app = FastAPI(lifespan=lifespan)


def to_dict(row):
    if row is None:
        return None
    d = dict(row)
    d["price"] = float(d["price"])
    return d


async def db_get(pid):
    stats["db_reads"] += 1
    if DB_LATENCY_MS:
        await asyncio.sleep(DB_LATENCY_MS / 1000)
    row = await app.state.pool.fetchrow("SELECT id, name, price, stock, description FROM products WHERE id=$1", pid)

    return to_dict(row)


def key(pid):   
    return f"product:{pid}"

@app.get("/products/{pid}")


async def get_product(pid: int, response: Response):   

    r = app.state.r
    if MODE == "none":
        row = await db_get(pid)
        response.headers["X-Cache"] = "BYPASS"
        if row is None:
            raise HTTPException(404)
        return row
    cached = await r.get(key(pid))
    #print("CACHE HIT" if cached is not None else "CACHE MISS")
    if cached is not None:
        if cached == NEG:
            stats["neg_hits"] += 1
            raise HTTPException(404)
        response.headers["X-Cache"] = "HIT"
        stats["hits"] += 1
        return json.loads(cached)
    
    stats["misses"] += 1
    row = await db_get(pid)
    if row is None:
        await r.set(key(pid),NEG,ex=NEG_TTL)
        raise HTTPException(404)
    await r.set(key(pid), json.dumps(row), ex=ttl())
    response.headers["X-Cache"] = "MISS"
    return row

class ProductUpdate(BaseModel):
    name: str
    price: Decimal
    stock: int


@app.put("/products/{pid}")
async def update_product(pid: int, body: ProductUpdate):

    row = to_dict(await app.state.pool.fetchrow("""UPDATE products SET name=$1, price=$2, stock=$3, updated_at=now()
           WHERE id=$4 RETURNING id, name, price, stock, description""", body.name, body.price, body.stock, pid))

    if row is None:
        raise HTTPException(404)

    r = app.state.r
    if MODE == "aside":
        await app.state.r.delete(key(pid))
    elif MODE == "writethrough":
        await r.set(key(pid), json.dumps(row), ex=ttl())
    return row


@app.delete("/products/{pid}")
async def delete_product(pid: int):
    res = await app.state.pool.execute("DELETE FROM products WHERE id=$1", pid)

    if res == "DELETE 0":
        raise HTTPException(404)

    if MODE != "none":
        await app.state.r.delete(key(pid))

    return {"deleted": pid}


@app.get("/stats")
async def get_stats():
    reads = stats["hits"] + stats["neg_hits"] + stats["misses"]
    ratio = (stats["hits"] + stats["neg_hits"]) / reads if reads else 0
    return {**stats, "reads": reads, "hit_ratio": round(ratio, 4)}


@app.post("/stats/reset")
async def reset_stats():
    for k in stats:
        stats[k] = 0
    return {"ok": True}



from contextlib import asynccontextmanager
import asyncpg
import os, random
import redis.asyncio as redis
from fastapi import FastAPI, HTTPException, Response
from dotenv import load_dotenv
import json


load_dotenv()


BASE_TTL = int(os.getenv("BASE_TTL", "60"))
JITTER = os.getenv("JITTER", "1") == "1"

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
    row = await app.state.pool.fetchrow("SELECT id, name, price, stock, description FROM products WHERE id=$1", pid)

    return to_dict(row)


def key(pid):   
    return f"product:{pid}"

@app.get("/products/{pid}")

async def get_product(pid: int, response: Response):
    
    r = app.state.r
    cached = await r.get(key(pid))
    #print("CACHE HIT" if cached is not None else "CACHE MISS")
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        return json.loads(cached)
    
    row = await db_get(pid)
    if row is None:
        raise HTTPException(404)
    await r.set(key(pid), json.dumps(row), ex=ttl())
    response.headers["X-Cache"] = "MISS"
    return row







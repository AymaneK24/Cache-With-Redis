# Stage 1: Cache-aside API with FastAPI, Redis and PostgreSQL

A small product API that puts Redis in front of PostgreSQL, built to answer one question with measurements instead of opinions:

> **What does a cache buy you, and what does it cost in correctness?**

The service can run in four cache modes, so the same code and the same load test can be compared strategy by strategy.

![Read latency by run](../public/image.png)

## What is in here

| Path                    | Purpose                                                                  |
| ----------------------- | ------------------------------------------------------------------------ |
| `main.py`               | The FastAPI app: cache-aside reads, invalidating writes, stats endpoints |
| `locustfile.py`         | The load test (80/20 hot-key traffic, missing ids, a few writes)         |
| `check_staleness.py`    | Proves which modes can return stale data                                 |
| `results/`              | Raw Locust CSVs, app counters, summary table, `charts/`                  |
| `../docker-compose.yml` | PostgreSQL 16 and Redis 7                                                |
| `../common/seed.py`     | Creates the `products` table with 100,000 rows                           |

## The four cache modes

Pick one with the `CACHE_MODE` environment variable.

| Mode           | Read                | Write                                           | Why it exists                |
| -------------- | ------------------- | ----------------------------------------------- | ---------------------------- |
| `none`         | always the database | database only                                   | the baseline                 |
| `ttl`          | cache-aside         | database only, cache left alone                 | shows the stale-data problem |
| `aside`        | cache-aside         | database, then **delete** the key               | the recommended default      |
| `writethrough` | cache-aside         | database, then **set** the key to the new value | warm cache after writes      |

Other settings: `BASE_TTL` (default 60 s), `NEG_TTL` (15 s, for "not found" markers), `JITTER` (1 = add up to 10% random TTL spread), `DB_LATENCY_MS` (adds an artificial delay to every database read to simulate a remote or busy database).

## Run it

From the project root (`redis-lab/`), in PowerShell:

```powershell
py -3.11 -m pip install fastapi uvicorn asyncpg redis locust requests pandas matplotlib
docker compose up -d
py -3.11 common/seed.py                       # prints: 100000 rows
$env:CACHE_MODE="aside"; py -3.11 -m uvicorn cache_aside.main:app --port 8000
```

Then try `http://localhost:8000/products/5` twice. The `X-Cache` response header goes from `MISS` to `HIT`. Interactive docs are at `/docs`.

Use **one** uvicorn worker while benchmarking: the hit and miss counters behind `/stats` live in that process's memory.

## Benchmark method

Every run uses the same workload (`locustfile.py`): 90% reads (80% of them on a hot set of 1,000 products, 20% across all 100,000), 5% reads of ids that do not exist, 5% writes to hot products. 50 users, 10 new users per second, 60 seconds.

### The run matrix

| Run name       | `CACHE_MODE` | `DB_LATENCY_MS` | Before starting                       |
| -------------- | ------------ | --------------- | ------------------------------------- |
| `none`         | none         | unset           | flush Redis                           |
| `aside-cold`   | aside        | unset           | flush Redis                           |
| `aside-warm`   | aside        | unset           | do **not** flush, repeat the cold run |
| `writethrough` | writethrough | unset           | flush Redis                           |
| `none-20ms`    | none         | 20              | flush Redis                           |
| `aside-20ms`   | aside        | 20              | flush Redis                           |

The two `-20ms` runs exist because a local PostgreSQL answers a primary-key lookup in about a millisecond, which makes a cache look underwhelming. In production the database is across a network and under load, and the artificial delay stands in for that.

### One run, step by step

```powershell
# 1. Terminal A: start the API in the mode for this run
$env:CACHE_MODE="aside"; $env:DB_LATENCY_MS="20"
py -3.11 -m uvicorn cache_aside.main:app --port 8000
#    (for runs without the delay:  Remove-Item Env:DB_LATENCY_MS)

# 2. Terminal B: start from a known state
docker compose exec redis redis-cli FLUSHALL
Invoke-RestMethod -Method Post http://localhost:8000/stats/reset

# 3. The load test (the run name is the --csv suffix)
py -3.11 -m locust -f cache_aside/locustfile.py --headless -u 50 -r 10 -t 60s --host http://localhost:8000 --csv cache_aside/results/aside-20ms

# 4. Save the API's own counters (adds hit ratio and DB reads to the report)
Invoke-RestMethod http://localhost:8000/stats | ConvertTo-Json | Set-Content cache_aside/results/aside-20ms_app.json
```

Locust writes `<run>_stats.csv`, `<run>_stats_history.csv`, `_failures.csv` and `_exceptions.csv`. Step 4 is optional but it is the only source of hit ratio, because Locust cannot see inside the cache.

### Build the charts and table

```powershell
py -3.11 cache_aside/make_charts.py
```

It reads every `*_stats.csv` in `results/`, writes the PNGs to `results/charts/`, writes `results/summary.csv` and `results/summary.md`, and replaces the table below with fresh numbers. Run it again after each new benchmark.

## Results

<!-- RESULTS:START -->

_Run `py -3.11 cache_aside/make_charts.py` after your benchmarks to fill in this table._

<!-- RESULTS:END -->

How to read the columns: **Read p50** is what a typical read feels, **p95** and **p99** are what the unlucky 5% and 1% feel. **Hit ratio** is the share of reads served by Redis. **DB reads / 100 GETs** is the fairest measure of how much load reached PostgreSQL, because the raw count grows with throughput.

## Observations

From the `aside-20ms` run (50 users, 60 s, 16,047 requests, 0 failures):

- **The server was saturated.** Throughput was 274.8 req/s and the average latency was 163 ms. By Little's law, concurrent users ≈ throughput × average latency, which gives about 45, nearly all 50 users. With no think time, the other users simply wait in line for a single Python process, so most of the 96 ms read median is queueing, not database time. The fastest request took 5 ms, which is the real cost of a cache hit with nothing queued.
- **Missing ids were the slowest endpoint** (median 260 ms), the opposite of what negative caching should do. The test draws them from 100,000 possible ids but sends only about 750 requests, so nearly every id is new and pays the full miss path. Negative caching only shows its value when the same missing ids are asked for repeatedly.
- **The 99.9th percentile jumped to 2,200 ms on every endpoint at once**, which points to a single stall (ramp-up, a container pause or garbage collection) rather than a trend.

To see the cache's effect without the queueing, re-run with fewer users (`-u 10`) or start uvicorn with `--workers 4`.

## Design notes

**Why invalidate on write instead of using a short TTL?** A TTL-only cache is stale for up to the TTL. Shortening it fixes correctness by throwing cache entries away, which lowers the hit ratio and sends load back to the database, so you pay on both sides. Deleting the key on write keeps staleness near zero while the TTL stays long. `check_staleness.py` demonstrates the difference: `ttl` mode returns the old price, `aside` and `writethrough` do not.

**Why keep a TTL anyway?** There is a small race. A reader misses and reads the old row, then a writer updates the database and deletes the (still empty) key, and finally the reader stores the old value. Nothing will delete it, so the TTL is the safety net that bounds how long the wrong value survives. The same applies if the process crashes between the database write and the cache delete.

**Order of operations on a write:** database first, then the cache. If the cache were changed first and the database write failed, the cache would hold something that never became true.

**Aside vs write-through.** Cache-aside is the default: simple, and it cannot cache a wrong value. Write-through keeps the cache warm after writes, which helps when an item is read right after it changes, but it does extra work for items nobody reads and two concurrent writers can leave the older value in the cache.

**TTL jitter.** Keys filled together with the same TTL expire together, and the database takes a wave of misses at once. Adding up to 10% random spread turns the wave into a trickle.

**Negative caching.** Storing a short-lived `__none__` marker for ids that do not exist stops repeated lookups of missing ids from hitting the database every time. Its TTL is deliberately short so a product created a moment later is not hidden for long. When you add `POST /products`, delete the marker for the new id.

## Known limits

- The hit and miss counters are in memory, so benchmarks need a single worker (Stage 11 replaces them with real metrics).
- The read/write race above is accepted and bounded by the TTL, not eliminated.
- When a hot key expires, every concurrent request for it can reach the database at once. That is the cache stampede, and it is the next stage.

import asyncio
import os
import asyncpg
from dotenv import load_dotenv

load_dotenv()

async def main():
    conn = await asyncpg.connect(
        user="aymane",
        password=os.environ["POSTGRES_PASSWORD"],
        host="localhost",
        port=5432,
        database="shop",
    )

    await conn.execute("""
        CREATE TABLE IF NOT EXISTS products (
            id SERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            price NUMERIC(10,2) NOT NULL,
            stock INT NOT NULL,
            description TEXT,
            updated_at TIMESTAMPTZ DEFAULT now()
        )
    """)

    await conn.execute("TRUNCATE products RESTART IDENTITY")

    await conn.execute("""
        INSERT INTO products (name, price, stock, description)
        SELECT 'Product ' || g,
               round((random()*499+1)::numeric, 2),
               (random()*1000)::int,
               repeat('x', 200)
        FROM generate_series(1, 100000) g
    """)

    print(await conn.fetchval("SELECT count(*) FROM products"), "rows")

asyncio.run(main())
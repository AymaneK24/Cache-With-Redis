import redis



r0 = redis.Redis(host="127.0.0.1", port=6379, db=0,  decode_responses=True)
r1 = redis.Redis(host="127.0.0.1", port=6379, db=1)
r0.set("name", "aymane")

print(r0.dbsize())

print(r0.keys())
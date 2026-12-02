import requests

B = "http://localhost:8000"

requests.get(f"{B}/products/1")
requests.put(f"{B}/products/1",json={"name": "X", "price": 800, "stock": 1})
got = requests.get(f"{B}/products/1").json()["price"]

print("OK" if got == 800 else f"STALE: got {got}")


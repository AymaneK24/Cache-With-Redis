import random
from locust import HttpUser, task, between


class ShopUser(HttpUser):
    wait_time = between(0.001, 0.01)

    @task(90)
    def read(self):
        pid = random.randint(1,1000) if random.random() < 0.8 else random.randint(1,100_00)
        self.client.get(f"/products/{pid}", name="GET /products/[id]")

    @task(5)
    def read_missing(self):
        with self.client.get(f"/products/{random.randint(200_000, 300_000)}",name="GET missing", catch_response=True) as resp:
            if resp.status_code == 404:
                resp.success()


    @task(5)
    def write(self):
        pid = random.randint(1, 1000)
        self.client.put(f"/products/{pid}", name="PUT /products/[id]",json={"name": f"Product {pid}", "price": 9.99, "stock": 5})


        



        


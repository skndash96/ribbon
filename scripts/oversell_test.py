"""Test deployed checkout against isolated, expiring shops (no customer stores)."""

import concurrent.futures
import json
import time
import urllib.request
import urllib.error
import uuid
import boto3

session = boto3.Session(region_name="ap-south-1")
outputs = {
    i["OutputKey"]: i["OutputValue"]
    for i in session.client("cloudformation").describe_stacks(StackName="ribbon")["Stacks"][0]["Outputs"]
}
table = session.resource("dynamodb").Table(outputs["TableName"])


def run(cap, stock, count, expected):
    slug = "check-" + uuid.uuid4().hex[:12]
    base = outputs["ApiUrl"] + "/store/" + slug
    pk = "M#" + slug
    for row in [
        dict(
            sk="PROFILE",
            name="Checkout test",
            live=True,
            theme="festive-berry",
            shopEmoji="🎂",
            slug=slug,
            upiVpa="example@upi",
        ),
        dict(sk="RULES", dailyCapacity=cap, rev=1),
        dict(sk="P#test", id="test", active=True, name="Test item", price=10, rev=1, stock=stock),
    ]:
        table.put_item(
            Item=dict(row, pk=pk, ttl=int(time.time()) + 172800),
            ConditionExpression="attribute_not_exists(pk)",
        )
    with urllib.request.urlopen(base, timeout=20) as r:
        day = json.load(r)["dates"][0]["date"]

    def submit(_):
        payload = dict(
            items=[dict(id="test", qty=1)],
            deliveryDate=day,
            customer=dict(name="Synthetic", address="Test only", phone="9000000000"),
        )
        req = urllib.request.Request(
            base + "/orders", json.dumps(payload).encode(), {"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=35) as r:
                return r.status
        except urllib.error.HTTPError as exc:
            if exc.code != 409:
                print(exc.read().decode()[:160])
            return exc.code

    with concurrent.futures.ThreadPoolExecutor(count) as workers:
        codes = list(workers.map(submit, range(count)))
    print(
        f"capacity={cap}, stock={stock}, parallel={count}: {codes.count(201)} created, {codes.count(409)} conflicts"
    )
    assert sorted(codes) == [201] * expected + [409] * (count - expected), codes

    def get(sk):
        return table.get_item(Key=dict(pk=pk, sk=sk), ConsistentRead=True)["Item"]

    assert get("CAP#" + day)["used"] == expected and get("P#test")["stock"] == stock - expected


if __name__ == "__main__":
    run(5, 30, 10, 5)
    run(8, 10, 1, 1)
    run(20, 3, 10, 3)

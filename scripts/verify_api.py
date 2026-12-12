import json
import os
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

USERS_URL = os.getenv("USERS_URL", "http://127.0.0.1:9001").rstrip("/")
MARKET_URL = os.getenv("MARKET_DATA_URL", "http://127.0.0.1:9002").rstrip("/")
PORTFOLIO_URL = os.getenv("PORTFOLIO_URL", "http://127.0.0.1:9003").rstrip("/")
ORDERS_URL = os.getenv("ORDERS_URL", "http://127.0.0.1:9004").rstrip("/")


def call_api(method: str, url: str, body: dict | None = None, headers: dict | None = None, timeout: float = 20.0):
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, hdrs, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        hdrs = {k.lower(): v for k, v in exc.headers.items()}
        return exc.code, hdrs, json.loads(raw) if raw else None


def new_email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@studenti-demo.it"


def create_user(email: str | None = None) -> tuple[str, str]:
    target = email or new_email("utente")
    st, _, body = call_api("POST", f"{USERS_URL}/api/v1/users", {"email": target})
    assert st == 201, (st, body)
    return body["user_id"], target


def open_portfolio(user_id: str) -> dict:
    st, _, body = call_api("POST", f"{PORTFOLIO_URL}/api/v1/portfolios", {"user_id": user_id})
    assert st == 201, (st, body)
    return body


def watch_symbol(user_id: str, symbol: str) -> None:
    st, _, body = call_api("POST", f"{MARKET_URL}/api/v1/watchlists/{user_id}", {"symbol": symbol})
    assert st in (201, 409), (st, body)


def check_health() -> None:
    for base in (USERS_URL, MARKET_URL, PORTFOLIO_URL, ORDERS_URL):
        st, _, body = call_api("GET", f"{base}/health")
        assert st == 200 and body["status"] == "ok", (base, st, body)
    print("[OK] healthcheck dei 4 servizi")


def check_happy_path() -> None:
    uid, email = create_user(new_email("base"))
    st, _, _ = call_api("POST", f"{USERS_URL}/api/v1/users", {"email": email.upper()})
    assert st == 409

    watch_symbol(uid, "IBM")
    st, _, latest = call_api("GET", f"{MARKET_URL}/api/v1/prices/IBM/latest")
    assert st == 200 and latest["is_stale"] is False
    price = Decimal(latest["close_price"])

    st, _, hist = call_api("GET", f"{MARKET_URL}/api/v1/prices/IBM/history?days=30")
    assert st == 200 and len(hist) == 30

    st, _, avg = call_api("GET", f"{MARKET_URL}/api/v1/prices/IBM/average?days=10")
    expected_avg = (sum(Decimal(b["close_price"]) for b in hist[-10:]) / Decimal(10)).quantize(Decimal("0.0001"))
    assert st == 200 and Decimal(avg["average_close"]) == expected_avg

    pf = open_portfolio(uid)
    assert Decimal(pf["cash_balance"]) == Decimal("10000.0000")

    corr_id = f"ord-ibm-{uuid.uuid4().hex[:6]}"
    st, hdrs, buy = call_api(
        "POST",
        f"{ORDERS_URL}/api/v1/orders",
        {"user_id": uid, "symbol": "IBM", "side": "BUY", "quantity": 5},
        {"Idempotency-Key": str(uuid.uuid4()), "X-Correlation-Id": corr_id},
    )
    assert st == 201 and buy["status"] == "FILLED"
    assert hdrs.get("x-correlation-id") == corr_id
    assert Decimal(buy["resulting_cash"]) == Decimal("10000.0000") - price * Decimal(5)

    st, _, sell = call_api(
        "POST",
        f"{ORDERS_URL}/api/v1/orders",
        {"user_id": uid, "symbol": "IBM", "side": "SELL", "quantity": 2},
        {"Idempotency-Key": str(uuid.uuid4())},
    )
    assert st == 201 and sell["status"] == "FILLED" and sell["resulting_shares"] == 3
    assert Decimal(sell["resulting_cash"]) == Decimal("10000.0000") - price * Decimal(3)

    st, _, no_price = call_api(
        "POST",
        f"{ORDERS_URL}/api/v1/orders",
        {"user_id": uid, "symbol": "XUNKN", "side": "BUY", "quantity": 1},
        {"Idempotency-Key": str(uuid.uuid4())},
    )
    assert st == 422 and no_price["rejection_code"] == "NO_PRICE_AVAILABLE"
    print("[OK] flusso base su titoli NYSE (IBM), media 10gg, BUY/SELL e rifiuto 422")


def check_idempotency() -> None:
    uid, _ = create_user(new_email("idem"))
    watch_symbol(uid, "KO")
    open_portfolio(uid)
    _, _, latest = call_api("GET", f"{MARKET_URL}/api/v1/prices/KO/latest")
    price = Decimal(latest["close_price"])

    key = str(uuid.uuid4())
    payload = {"user_id": uid, "symbol": "KO", "side": "BUY", "quantity": 4}
    st1, _, r1 = call_api("POST", f"{ORDERS_URL}/api/v1/orders", payload, {"Idempotency-Key": key})
    st2, hdrs2, r2 = call_api("POST", f"{ORDERS_URL}/api/v1/orders", payload, {"Idempotency-Key": key})
    assert st1 == 201 and st2 == 200 and hdrs2.get("x-idempotent-replay") == "true"
    assert r1["order_id"] == r2["order_id"]

    st_conf, _, _ = call_api(
        "POST",
        f"{ORDERS_URL}/api/v1/orders",
        {"user_id": uid, "symbol": "KO", "side": "BUY", "quantity": 12},
        {"Idempotency-Key": key},
    )
    assert st_conf == 409

    par_key = str(uuid.uuid4())
    par_payload = {"user_id": uid, "symbol": "KO", "side": "BUY", "quantity": 2}
    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(
            pool.map(
                lambda _: call_api("POST", f"{ORDERS_URL}/api/v1/orders", par_payload, {"Idempotency-Key": par_key}),
                range(10),
            )
        )
    assert all(st in (200, 201) for st, _, _ in results)
    assert len({body["order_id"] for _, _, body in results}) == 1

    _, _, pf = call_api("GET", f"{PORTFOLIO_URL}/api/v1/portfolios/{uid}")
    assert Decimal(pf["cash_balance"]) == Decimal("10000.0000") - price * Decimal(6)
    assert pf["positions"] == [{"symbol": "KO", "shares": 6}]
    print("[OK] idempotenza sequenziale, conflitto 409 e 10 replay paralleli su KO (Invariante 2)")


def check_concurrency_invariants() -> None:
    uid, _ = create_user(new_email("conc"))
    watch_symbol(uid, "JPM")
    open_portfolio(uid)
    _, _, latest = call_api("GET", f"{MARKET_URL}/api/v1/prices/JPM/latest")
    price = Decimal(latest["close_price"])

    qty = int(Decimal("3500") / price) + 1
    expected_fills = int(Decimal("10000.0000") // (price * Decimal(qty)))
    assert expected_fills >= 1

    def send_order(side: str):
        return call_api(
            "POST",
            f"{ORDERS_URL}/api/v1/orders",
            {"user_id": uid, "symbol": "JPM", "side": side, "quantity": qty},
            {"Idempotency-Key": str(uuid.uuid4())},
        )

    with ThreadPoolExecutor(max_workers=20) as pool:
        buys = list(pool.map(lambda _: send_order("BUY"), range(20)))
    filled_buys = [b for _, _, b in buys if b["status"] == "FILLED"]
    rejected_buys = [b for _, _, b in buys if b["status"] == "REJECTED"]
    assert len(filled_buys) == expected_fills
    assert all(b["rejection_code"] == "INSUFFICIENT_FUNDS" for b in rejected_buys)

    _, _, pf = call_api("GET", f"{PORTFOLIO_URL}/api/v1/portfolios/{uid}")
    cash_after = Decimal(pf["cash_balance"])
    assert cash_after >= Decimal("0")
    assert cash_after == Decimal("10000.0000") - sum(Decimal(b["total_amount"]) for b in filled_buys)

    with ThreadPoolExecutor(max_workers=10) as pool:
        sells = list(pool.map(lambda _: send_order("SELL"), range(10)))
    filled_sells = [s for _, _, s in sells if s["status"] == "FILLED"]
    rejected_sells = [s for _, _, s in sells if s["status"] == "REJECTED"]
    assert len(filled_sells) == expected_fills
    assert all(s["rejection_code"] == "INSUFFICIENT_HOLDINGS" for s in rejected_sells)

    _, _, pf_final = call_api("GET", f"{PORTFOLIO_URL}/api/v1/portfolios/{uid}")
    assert Decimal(pf_final["cash_balance"]) == Decimal("10000.0000")
    assert pf_final["positions"] == []
    print("[OK] 20 BUY + 10 SELL paralleli su JPM: saldi non negativi e conservazione (Invarianti 1 e 3)")


def check_delete_and_race() -> None:
    uid, email = create_user(new_email("del"))
    watch_symbol(uid, "DIS")
    open_portfolio(uid)

    with ThreadPoolExecutor(max_workers=7) as pool:
        futures = [
            pool.submit(
                call_api,
                "POST",
                f"{ORDERS_URL}/api/v1/orders",
                {"user_id": uid, "symbol": "DIS", "side": "BUY", "quantity": 1},
                {"Idempotency-Key": str(uuid.uuid4())},
            )
            for _ in range(6)
        ]
        del_future = pool.submit(call_api, "DELETE", f"{USERS_URL}/api/v1/users/{uid}")
        order_res = [f.result() for f in futures]
        del_st, _, _ = del_future.result()

    assert del_st == 204
    assert all(st == 201 for st, _, _ in order_res)
    filled = [b for _, _, b in order_res if b["status"] == "FILLED"]
    rejected = [b for _, _, b in order_res if b["status"] == "REJECTED"]
    assert all(b["rejection_code"] == "PORTFOLIO_CLOSED" for b in rejected)

    st_u, _, _ = call_api("GET", f"{USERS_URL}/api/v1/users/{uid}")
    assert st_u == 404
    _, _, pf = call_api("GET", f"{PORTFOLIO_URL}/api/v1/portfolios/{uid}")
    assert pf["status"] == "CLOSED"
    assert Decimal(pf["cash_balance"]) == Decimal("10000.0000") - sum(
        (Decimal(b["total_amount"]) for b in filled), Decimal("0")
    )

    new_uid, _ = create_user(email)
    assert new_uid != uid
    print("[OK] Hard Delete coordinato su DIS, chiusura portafoglio, race con ordini e ri-registrazione")


if __name__ == "__main__":
    check_health()
    check_happy_path()
    check_idempotency()
    check_concurrency_invariants()
    check_delete_and_race()
    print("Tutte le verifiche API e invarianti completate con successo.")

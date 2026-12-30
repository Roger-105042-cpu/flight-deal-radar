from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable

from app.db import get_conn, init_db


@dataclass(frozen=True)
class DealRecord:
    origin: str
    destination: str
    airline: str
    flight_number: str
    departure_date: date
    return_date: date
    price: int
    currency: str = "TWD"
    booking_url: str = ""
    source: str = "radar-baseline"


def build_deals(today: date | None = None) -> list[DealRecord]:
    base = today or date.today()
    routes = [
        ("KHH", "NRT", "台灣虎航", "IT280", 14, 5, 8800),
        ("KHH", "KIX", "中華航空", "CI176", 21, 5, 10900),
        ("KHH", "FUK", "台灣虎航", "IT260", 35, 4, 7900),
        ("TPE", "NRT", "日本航空", "JL802", 28, 6, 13800),
        ("TPE", "KIX", "長榮航空", "BR178", 45, 5, 11500),
        ("TPE", "ICN", "星宇航空", "JX850", 60, 4, 9600),
    ]
    deals: list[DealRecord] = []
    for origin, dest, airline, flight_no, offset_days, stay_days, price in routes:
        dep = base + timedelta(days=offset_days)
        ret = dep + timedelta(days=stay_days)
        deals.append(
            DealRecord(
                origin=origin,
                destination=dest,
                airline=airline,
                flight_number=flight_no,
                departure_date=dep,
                return_date=ret,
                price=price,
                source="radar-baseline",
            )
        )
    return deals


def upsert_deals(deals: Iterable[DealRecord]) -> int:
    sql = """
        INSERT INTO flight_deals (
            origin, destination, airline, flight_number,
            departure_date, return_date, price, currency,
            booking_url, source, synced_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
        ON CONFLICT (origin, destination, departure_date, airline)
        DO UPDATE SET
            flight_number = EXCLUDED.flight_number,
            return_date = EXCLUDED.return_date,
            price = EXCLUDED.price,
            currency = EXCLUDED.currency,
            booking_url = EXCLUDED.booking_url,
            source = EXCLUDED.source,
            synced_at = NOW();
    """
    rows = [
        (
            d.origin, d.destination, d.airline, d.flight_number,
            d.departure_date, d.return_date, d.price, d.currency,
            d.booking_url, d.source,
        )
        for d in deals
    ]
    if not rows:
        return 0

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.executemany(sql, rows)
    return len(rows)


def main() -> None:
    init_db()
    deals = build_deals()
    count = upsert_deals(deals)
    print(f"[daily_sync] upserted {count} deals into flight_deals")


if __name__ == "__main__":
    main()

import os
import random
from datetime import date, timedelta
from urllib.parse import urlparse
import httpx
import psycopg
from psycopg.rows import dict_row
from app.db import init_db, get_database_url

SEED_ROUTES = [
    # 高雄 KHH 出發傳航
    ("KHH", "NRT", "東京成田", "中華航空", "CI126", True, "12:50", "午", "含託運23kg", 11800, 0),
    ("KHH", "NRT", "東京成田", "中華航空", "CI102", True, "07:30", "早", "含託運23kg", 12500, 0),
    ("KHH", "NRT", "東京成田", "長榮航空", "BR108", True, "07:00", "早", "含託運23kg", 12900, 0),
    ("KHH", "KIX", "大阪關西", "中華航空", "CI176", True, "15:25", "午", "含託運23kg", 10900, 0),
    ("KHH", "KIX", "大阪關西", "長榮航空", "BR182", True, "07:05", "早", "含託運23kg", 11600, 0),
    ("KHH", "ICN", "首爾仁川", "長榮航空", "BR172", True, "15:30", "午", "含託運23kg", 8600, 0),
    # 台北 TPE 出發傳航
    ("TPE", "NRT", "東京成田", "中華航空", "CI108", True, "14:40", "午", "含託運23kg", 11500, 0),
    ("TPE", "NRT", "東京成田", "中華航空", "CI100", True, "09:30", "早", "含託運23kg", 12200, 0),
    ("TPE", "NRT", "東京成田", "長榮航空", "BR184", True, "07:55", "早", "含託運23kg", 12400, 0),
    # 廉航對照（含預估來回託運加價）
    ("KHH", "NRT", "東京成田", "台灣虎航", "IT280", False, "08:00", "早", "含估託運+2600", 7200, 2600),
]

SEED_PROMOS = [
    (
        "星宇航空聯名卡與 JCB 日韓來回折扣",
        "星宇航空",
        "KHH/TPE",
        "2027 上半年（依活動禁運期排除）",
        "留意聯名卡指定航線折扣及 2027 年 JCB 極緻卡日韓單點來回優惠碼活動。",
        "https://www.starlux-airlines.com",
    ),
    (
        "國泰航空聯名卡指定航點 88 折起",
        "國泰航空",
        "KHH/TPE",
        "即日起至 2027/06/30",
        "台新國泰航空聯名卡指定航點享折扣，訂票前請確認旺季禁運日期。",
        "https://www.cathaypacific.com",
    ),
]


def get_ssl_conn():
    url = get_database_url().strip()
    if "localhost" not in url and "127.0.0.1" not in url and "sslmode=" not in url:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}sslmode=require"
    parsed = urlparse(url)
    db_name = parsed.path.lstrip("/") if parsed.path else ""
    print(f"[DB] 連線目標: host={parsed.hostname}, port={parsed.port or 5432}, db={db_name}")
    return psycopg.connect(url, row_factory=dict_row, connect_timeout=15)


def fetch_serpapi_price(origin: str, dest: str, dep: str, ret: str) -> int | None:
    api_key = os.getenv("SERPAPI_KEY", "").strip()
    if not api_key:
        return None
    params = {
        "engine": "google_flights",
        "departure_id": origin,
        "arrival_id": dest,
        "outbound_date": dep,
        "return_date": ret,
        "currency": "TWD",
        "hl": "zh-tw",
        "api_key": api_key,
    }
    try:
        r = httpx.get("https://serpapi.com/search.json", params=params, timeout=20)
        r.raise_for_status()
        data = r.json()
        insights = data.get("price_insights", {})
        if insights.get("lowest_price"):
            return int(insights["lowest_price"])
        flights = data.get("best_flights") or data.get("other_flights") or []
        if flights and flights[0].get("price"):
            return int(flights[0]["price"])
    except Exception as e:
        print(f"[SerpApi] {origin}->{dest} 查詢失敗: {e}")
    return None


def send_telegram(text: str):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return
    try:
        resp = httpx.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=10,
        )
        resp.raise_for_status()
        print("[Telegram] 推播成功")
    except Exception as e:
        print(f"[Telegram] 推播失敗: {e}")


def main():
    init_db()
    today = date.today()
    dep_date = today + timedelta(days=45)
    ret_date = dep_date + timedelta(days=5)

    lines = [f"✈️ 機票雷達日報 ({today.isoformat()})"]
    upserted_prices = 0
    upserted_deals = 0

    with get_ssl_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM price_history;")
            before_cnt = cur.fetchone()["cnt"]
            cur.execute("SELECT COUNT(*) AS cnt FROM flight_deals;")
            deals_before = cur.fetchone()["cnt"]

            for item in SEED_ROUTES:
                (
                    origin, dest, dest_city, airline, flight_no,
                    is_fs, dep_time, slot, bag_note, base_price, bag_fee,
                ) = item
                cur.execute(
                    """
                    INSERT INTO routes (
                        origin, dest, dest_city, airline, flight_no,
                        is_full_service, depart_time, time_slot, baggage_note
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (origin, dest, flight_no)
                    DO UPDATE SET
                        depart_time = EXCLUDED.depart_time,
                        time_slot = EXCLUDED.time_slot,
                        baggage_note = EXCLUDED.baggage_note
                    RETURNING id;
                    """,
                    (origin, dest, dest_city, airline, flight_no, is_fs, dep_time, slot, bag_note),
                )
                route_id = cur.fetchone()["id"]

                live_price = fetch_serpapi_price(origin, dest, dep_date.isoformat(), ret_date.isoformat())
                if live_price is not None:
                    price = live_price
                    source = "serpapi"
                else:
                    price = base_price + random.randint(-400, 400)
                    source = "seed"

                cur.execute(
                    """
                    INSERT INTO price_history (
                        route_id, depart_date, return_date,
                        price_twd, baggage_fee_twd, fetched_date, source
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (route_id, depart_date, return_date, fetched_date)
                    DO UPDATE SET
                        price_twd = EXCLUDED.price_twd,
                        baggage_fee_twd = EXCLUDED.baggage_fee_twd,
                        source = EXCLUDED.source;
                    """,
                    (route_id, dep_date, ret_date, price, bag_fee, today, source),
                )
                upserted_prices += 1

                total_price = price + bag_fee
                cur.execute(
                    """
                    INSERT INTO flight_deals (
                        origin, destination, airline, flight_number,
                        departure_date, return_date, price, currency,
                        booking_url, source, synced_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, 'TWD', %s, %s, NOW())
                    ON CONFLICT (origin, destination, departure_date, airline)
                    DO UPDATE SET
                        flight_number = EXCLUDED.flight_number,
                        return_date = EXCLUDED.return_date,
                        price = EXCLUDED.price,
                        source = EXCLUDED.source,
                        synced_at = NOW();
                    """,
                    (
                        origin,
                        dest,
                        airline,
                        flight_no,
                        dep_date,
                        ret_date,
                        total_price,
                        "https://www.google.com/travel/flights",
                        source,
                    ),
                )
                upserted_deals += 1
                lines.append(f"• {origin}→{dest} {airline}({flight_no}): NT$ {total_price:,}")

            for title, airline, scope, window, summary, url in SEED_PROMOS:
                cur.execute(
                    """
                    INSERT INTO promos (
                        title, airline, origin_scope, travel_window,
                        summary, source_url, published_date
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (title, airline) DO NOTHING;
                    """,
                    (title, airline, scope, window, summary, url, today),
                )

            cur.execute("SELECT COUNT(*) AS cnt FROM routes;")
            routes_cnt = cur.fetchone()["cnt"]
            cur.execute("SELECT COUNT(*) AS cnt FROM price_history;")
            after_cnt = cur.fetchone()["cnt"]
            cur.execute("SELECT COUNT(*) AS cnt FROM flight_deals;")
            deals_after = cur.fetchone()["cnt"]
            cur.execute("SELECT COUNT(*) AS cnt FROM promos;")
            promos_cnt = cur.fetchone()["cnt"]

        conn.commit()

    print(
        f"[SYNC] 完成：本次處理 {upserted_prices} 筆價格 / {upserted_deals} 筆 deals | "
        f"routes={routes_cnt} | price_history={before_cnt}->{after_cnt} | "
        f"flight_deals={deals_before}->{deals_after} | promos={promos_cnt}"
    )
    send_telegram("\n".join(lines[:12]))


if __name__ == "__main__":
    main()

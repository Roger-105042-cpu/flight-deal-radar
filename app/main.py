import os
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Optional
from fastapi import FastAPI, Request, Query
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from app.db import init_db, get_conn

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.getenv("DATABASE_URL"):
        init_db()
    yield

app = FastAPI(title="Flight Deal Radar", lifespan=lifespan)

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/api/deals")
def get_deals(
    origin: Optional[str] = Query(None, description="KHH 或 TPE"),
    dest: Optional[str] = Query(None, description="目的地代碼如 NRT, KIX, ICN"),
    slot: Optional[str] = Query(None, description="早 / 午 / 晚"),
    full_service_only: bool = Query(False),
    pax: int = Query(4, ge=1, le=9),
):
    filters = ["r.active = TRUE"]
    params = []

    if origin and origin != "ALL":
        filters.append("r.origin = %s")
        params.append(origin.upper())
    if dest and dest != "ALL":
        filters.append("r.dest = %s")
        params.append(dest.upper())
    if slot and slot != "ALL":
        filters.append("r.time_slot = %s")
        params.append(slot)
    if full_service_only:
        filters.append("r.is_full_service = TRUE")

    where_sql = " AND ".join(filters)

    query = f"""
        WITH ranked AS (
            SELECT
                p.route_id,
                p.depart_date,
                p.return_date,
                p.price_twd,
                p.baggage_fee_twd,
                p.fetched_date,
                p.source,
                LAG(p.price_twd) OVER (
                    PARTITION BY p.route_id, p.depart_date, p.return_date
                    ORDER BY p.fetched_date
                ) AS prev_price_twd,
                ROW_NUMBER() OVER (
                    PARTITION BY p.route_id, p.depart_date, p.return_date
                    ORDER BY p.fetched_date DESC
                ) AS rn
            FROM price_history p
        )
        SELECT
            r.origin, r.dest, r.dest_city, r.airline, r.flight_no,
            r.is_full_service, r.depart_time, r.time_slot, r.baggage_note,
            rk.depart_date::text, rk.return_date::text,
            rk.price_twd, rk.baggage_fee_twd,
            (rk.price_twd + rk.baggage_fee_twd) AS total_per_pax,
            ((rk.price_twd + rk.baggage_fee_twd) * %s) AS total_for_pax,
            CASE WHEN rk.prev_price_twd IS NOT NULL THEN rk.price_twd - rk.prev_price_twd ELSE 0 END AS diff_twd,
            rk.fetched_date::text,
            rk.source
        FROM ranked rk
        JOIN routes r ON r.id = rk.route_id
        WHERE rk.rn = 1 AND {where_sql}
        ORDER BY (rk.price_twd + rk.baggage_fee_twd) ASC
        LIMIT 100;
    """

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query, [pax] + params)
            rows = cur.fetchall()
    return {"pax": pax, "count": len(rows), "deals": rows}

@app.get("/api/promos")
def get_promos():
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT title, airline, origin_scope, travel_window, summary, source_url, published_date::text
                FROM promos
                ORDER BY published_date DESC, id DESC
                LIMIT 20;
            """)
            rows = cur.fetchall()
    return {"count": len(rows), "promos": rows}

@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

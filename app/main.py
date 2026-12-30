from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from starlette.requests import Request

from app.db import get_conn, init_db

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

ALLOWED_DATE_COLUMNS = {
    "departure_date": "departure_date",
    "synced_at": "synced_at",
    "created_at": "created_at",
}


def _parse_iso_date(value: Optional[str], name: str) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"{name} 格式需為 YYYY-MM-DD") from exc


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        init_db()
    except Exception as exc:
        print(f"[startup] init_db warning: {exc}")
    yield


app = FastAPI(title="Flight Deal Radar", lifespan=lifespan)


@app.get("/health")
def health():
    try:
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                cur.fetchone()
        return {"status": "ok", "db": "connected"}
    except Exception as exc:
        return {"status": "degraded", "db": "error", "detail": str(exc)}


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(request=request, name="index.html")


@app.get("/api/deals")
def list_deals(
    origin: Optional[str] = Query(default=None, description="如 KHH, TPE"),
    destination: Optional[str] = Query(default=None, description="如 NRT, KIX"),
    start_date: Optional[str] = Query(default=None, description="YYYY-MM-DD"),
    end_date: Optional[str] = Query(default=None, description="YYYY-MM-DD"),
    date_field: Literal["departure_date", "synced_at", "created_at"] = "departure_date",
    max_price: Optional[int] = Query(default=None, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
):
    start_d = _parse_iso_date(start_date, "start_date")
    end_d = _parse_iso_date(end_date, "end_date")
    if start_d and end_d and start_d > end_d:
        raise HTTPException(status_code=400, detail="start_date 不能晚於 end_date")

    col = ALLOWED_DATE_COLUMNS[date_field]
    where: list[str] = []
    params: list[object] = []

    if origin and origin.strip():
        where.append("UPPER(origin) = UPPER(%s)")
        params.append(origin.strip())
    if destination and destination.strip():
        where.append("UPPER(destination) = UPPER(%s)")
        params.append(destination.strip())
    if max_price is not None:
        where.append("price <= %s")
        params.append(max_price)

    if col in ("synced_at", "created_at"):
        if start_d:
            where.append(f"{col} >= %s")
            params.append(datetime.combine(start_d, time.min))
        if end_d:
            where.append(f"{col} < %s")
            params.append(datetime.combine(end_d + timedelta(days=1), time.min))
    else:
        if start_d:
            where.append(f"{col} >= %s")
            params.append(start_d)
        if end_d:
            where.append(f"{col} <= %s")
            params.append(end_d)

    sql = f"""
        SELECT
            id, origin, destination, airline, flight_number,
            departure_date, return_date, price, currency,
            booking_url, source, synced_at, created_at
        FROM flight_deals
        {("WHERE " + " AND ".join(where)) if where else ""}
        ORDER BY price ASC, departure_date ASC, id DESC
        LIMIT %s
    """
    params.append(limit)

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()

    return {"count": len(rows), "items": rows}

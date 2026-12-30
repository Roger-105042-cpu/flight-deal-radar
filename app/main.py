from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from starlette.requests import Request

from app.db import get_conn, init_db

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

router = APIRouter()

ALLOWED_DATE_COLUMNS = {
    "departure_date": "departure_date",
    "depart_date": "depart_date",
    "synced_at": "synced_at",
    "created_at": "created_at",
}


def _parse_iso_date(value: Optional[str], name: str) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{name} 格式需為 YYYY-MM-DD")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # 若啟動時 DB 暫時不可用，先記錄但不卡死 uvicorn 綁定埠號
    try:
        init_db()
    except Exception as exc:
        print(f"[startup] init_db warning: {exc}")
    yield


app = FastAPI(title="Flight Deal Radar", lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    index_file = TEMPLATES_DIR / "index.html"
    if index_file.exists():
        return templates.TemplateResponse(request=request, name="index.html")
    return HTMLResponse("<h1>Flight Deal Radar</h1><p>index.html not found</p>")


@router.get("/api/deals")
def list_deals(
    origin: Optional[str] = Query(default=None, description="如 KHH, TPE"),
    destination: Optional[str] = Query(default=None, description="如 NRT, KIX"),
    start_date: Optional[str] = Query(default=None, description="起始日 YYYY-MM-DD"),
    end_date: Optional[str] = Query(default=None, description="結束日 YYYY-MM-DD"),
    date_field: Literal["departure_date", "depart_date", "synced_at", "created_at"] = "departure_date",
    max_price: Optional[int] = Query(default=None, ge=0, description="最高票價"),
    limit: int = Query(default=100, ge=1, le=500),
):
    start_d = _parse_iso_date(start_date, "start_date")
    end_d = _parse_iso_date(end_date, "end_date")
    if start_d and end_d and start_d > end_d:
        raise HTTPException(status_code=400, detail="start_date 不能晚於 end_date")

    col = ALLOWED_DATE_COLUMNS[date_field]
    where = []
    params = []

    if origin:
        where.append("UPPER(origin) = UPPER(%s)")
        params.append(origin.strip())
    if destination:
        where.append("UPPER(destination) = UPPER(%s)")
        params.append(destination.strip())
    if max_price is not None:
        where.append("price <= %s")
        params.append(max_price)

    # 若為 TIMESTAMPTZ 欄位（如 synced_at / created_at），改用半開區間避免時區漏資料
    if col in ("synced_at", "created_at"):
        if start_d:
            start_dt = datetime.combine(start_d, time.min)
            where.append(f"{col} >= %s")
            params.append(start_dt)
        if end_d:
            end_dt = datetime.combine(end_d + timedelta(days=1), time.min)
            where.append(f"{col} < %s")
            params.append(end_dt)
    else:
        if start_d:
            where.append(f"{col} >= %s")
            params.append(start_d)
        if end_d:
            where.append(f"{col} <= %s")
            params.append(end_d)

    sql = f"""
        SELECT *
        FROM flight_deals
        {("WHERE " + " AND ".join(where)) if where else ""}
        ORDER BY price ASC, id DESC
        LIMIT %s
    """
    params.append(limit)

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()

    return {"count": len(rows), "items": rows}


app.include_router(router)

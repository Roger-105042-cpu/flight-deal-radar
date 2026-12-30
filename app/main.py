from datetime import date, datetime, time, timedelta
from typing import Literal, Optional
from fastapi import APIRouter, HTTPException, Query
from app.db import get_conn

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

@router.get("/api/deals")
def list_deals(
    origin: Optional[str] = Query(default=None, description="如 KHH, TPE"),
    destination: Optional[str] = Query(default=None, description="如 NRT, KIX"),
    start_date: Optional[str] = Query(default=None, description="起始日 YYYY-MM-DD"),
    end_date: Optional[str] = Query(default=None, description="結束日 YYYY-MM-DD"),
    date_field: Literal["departure_date", "depart_date", "synced_at", "created_at"] = "departure_date",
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

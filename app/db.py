from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import psycopg
from psycopg.rows import dict_row


def get_database_url() -> str:
    """取得並正規化 PostgreSQL 連線字串（外部連線自動補 sslmode=require）。"""
    raw_url = (os.getenv("DATABASE_URL") or "").strip()
    if not raw_url:
        raise RuntimeError("尚未設定 DATABASE_URL 環境變數")

    # 相容部分平台輸出的 postgres:// 前綴
    if raw_url.startswith("postgres://"):
        raw_url = "postgresql://" + raw_url[len("postgres://") :]

    parsed = urlsplit(raw_url)
    host = (parsed.hostname or "").lower()
    query_params = dict(parse_qsl(parsed.query, keep_blank_values=True))

    # Render 外部連線通常需要 SSL；本機或內部主機則不強制覆蓋
    is_local_or_internal = (
        host in {"localhost", "127.0.0.1", "::1"}
        or (host != "" and "." not in host)
    )
    if not is_local_or_internal and "sslmode" not in query_params:
        query_params["sslmode"] = "require"

    normalized_query = urlencode(query_params)
    return urlunsplit(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            normalized_query,
            parsed.fragment,
        )
    )


@contextmanager
def get_conn() -> Iterator[psycopg.Connection]:
    """取得 psycopg 連線（dict_row），離開區塊自動 commit / rollback 與關閉。"""
    dsn = get_database_url()
    conn = psycopg.connect(dsn, row_factory=dict_row, connect_timeout=15)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _column_exists(cur: psycopg.Cursor, table_name: str, column_name: str) -> bool:
    cur.execute(
        """
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = %s
          AND column_name = %s
        LIMIT 1
        """,
        (table_name, column_name),
    )
    return cur.fetchone() is not None


def _ensure_indexes(cur: psycopg.Cursor) -> None:
    """依實際存在的欄位建立查詢索引，避免因欄位命名差異導致啟動失敗。"""
    table_name = "flight_deals"

    # 若資料表尚未建立則略過
    cur.execute(
        """
        SELECT 1
        FROM information_schema.tables
        WHERE table_schema = 'public'
          AND table_name = %s
        LIMIT 1
        """,
        (table_name,),
    )
    if cur.fetchone() is None:
        return

    if _column_exists(cur, table_name, "departure_date"):
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_flight_deals_departure_date
            ON flight_deals (departure_date);
            """
        )

    if _column_exists(cur, table_name, "depart_date"):
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_flight_deals_depart_date
            ON flight_deals (depart_date);
            """
        )

    if _column_exists(cur, table_name, "synced_at"):
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_flight_deals_synced_at
            ON flight_deals (synced_at DESC);
            """
        )

    if _column_exists(cur, table_name, "origin") and _column_exists(cur, table_name, "destination"):
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_flight_deals_route
            ON flight_deals (origin, destination);
            """
        )


def init_db() -> None:
    """初始化資料表與查詢索引（供 worker/daily_sync.py 與 FastAPI 啟動呼叫）。"""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS flight_deals (
                    id BIGSERIAL PRIMARY KEY,
                    origin VARCHAR(8) NOT NULL,
                    destination VARCHAR(8) NOT NULL,
                    airline VARCHAR(64),
                    flight_number VARCHAR(32),
                    departure_date DATE,
                    return_date DATE,
                    price INTEGER NOT NULL,
                    currency VARCHAR(8) DEFAULT 'TWD',
                    booking_url TEXT,
                    source VARCHAR(64),
                    synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            _ensure_indexes(cur)

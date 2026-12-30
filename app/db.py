from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import psycopg
from psycopg.rows import dict_row


def get_database_url() -> str:
    raw_url = (os.getenv("DATABASE_URL") or "").strip()
    if not raw_url:
        raise RuntimeError("尚未設定 DATABASE_URL 環境變數")

    if raw_url.startswith("postgres://"):
        raw_url = "postgresql://" + raw_url[len("postgres://") :]

    parsed = urlsplit(raw_url)
    host = (parsed.hostname or "").lower()
    query_params = dict(parse_qsl(parsed.query, keep_blank_values=True))

    is_local_or_internal = (
        host in {"localhost", "127.0.0.1", "::1"}
        or (host != "" and "." not in host)
    )
    if not is_local_or_internal and "sslmode" not in query_params:
        query_params["sslmode"] = "require"

    return urlunsplit(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            urlencode(query_params),
            parsed.fragment,
        )
    )


@contextmanager
def get_conn() -> Iterator[psycopg.Connection]:
    conn = psycopg.connect(get_database_url(), row_factory=dict_row, connect_timeout=15)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS flight_deals (
                    id BIGSERIAL PRIMARY KEY,
                    origin VARCHAR(8) NOT NULL,
                    destination VARCHAR(8) NOT NULL,
                    airline VARCHAR(64) NOT NULL,
                    flight_number VARCHAR(32) DEFAULT '',
                    departure_date DATE NOT NULL,
                    return_date DATE,
                    price INTEGER NOT NULL,
                    currency VARCHAR(8) NOT NULL DEFAULT 'TWD',
                    booking_url TEXT DEFAULT '',
                    source VARCHAR(64) NOT NULL DEFAULT 'seed',
                    synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    CONSTRAINT uq_flight_deals_route_date_airline
                        UNIQUE (origin, destination, departure_date, airline)
                );

                CREATE INDEX IF NOT EXISTS idx_flight_deals_departure_date
                    ON flight_deals (departure_date);

                CREATE INDEX IF NOT EXISTS idx_flight_deals_synced_at
                    ON flight_deals (synced_at DESC);

                CREATE INDEX IF NOT EXISTS idx_flight_deals_route_price
                    ON flight_deals (origin, destination, price);
                """
            )

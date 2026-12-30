import os
import psycopg
from psycopg.rows import dict_row

def get_database_url() -> str:
    url = os.getenv("DATABASE_URL", "")
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    if not url:
        raise RuntimeError("尚未設定 DATABASE_URL 環境變數")
    return url

def get_conn():
    return psycopg.connect(get_database_url(), row_factory=dict_row)

def init_db():
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS routes (
                    id SERIAL PRIMARY KEY,
                    origin VARCHAR(3) NOT NULL,
                    dest VARCHAR(3) NOT NULL,
                    dest_city VARCHAR(40) NOT NULL,
                    airline VARCHAR(40) NOT NULL,
                    flight_no VARCHAR(16) NOT NULL,
                    is_full_service BOOLEAN NOT NULL DEFAULT TRUE,
                    depart_time VARCHAR(5) NOT NULL,
                    time_slot VARCHAR(10) NOT NULL,
                    baggage_note VARCHAR(60) NOT NULL DEFAULT '含託運23kg',
                    active BOOLEAN NOT NULL DEFAULT TRUE,
                    UNIQUE (origin, dest, flight_no)
                );
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS price_history (
                    id SERIAL PRIMARY KEY,
                    route_id INT NOT NULL REFERENCES routes(id) ON DELETE CASCADE,
                    depart_date DATE NOT NULL,
                    return_date DATE NOT NULL,
                    price_twd INT NOT NULL,
                    baggage_fee_twd INT NOT NULL DEFAULT 0,
                    fetched_date DATE NOT NULL DEFAULT CURRENT_DATE,
                    source VARCHAR(30) NOT NULL DEFAULT 'seed',
                    UNIQUE (route_id, depart_date, return_date, fetched_date)
                );
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS promos (
                    id SERIAL PRIMARY KEY,
                    title VARCHAR(180) NOT NULL,
                    airline VARCHAR(60) NOT NULL,
                    origin_scope VARCHAR(30) NOT NULL DEFAULT 'KHH/TPE',
                    travel_window VARCHAR(100) NOT NULL,
                    summary TEXT NOT NULL,
                    source_url TEXT,
                    published_date DATE NOT NULL DEFAULT CURRENT_DATE,
                    UNIQUE (title, airline)
                );
            """)
        conn.commit()

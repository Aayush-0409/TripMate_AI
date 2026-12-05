"""User-scoped persistence for Amadeus search offers, priced quotes and bookings."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg.types.json import Jsonb
from auth import get_connection


def init_flight_db() -> None:
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS flight_search_offers (
                id UUID PRIMARY KEY,
                user_id UUID NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
                offer_json JSONB NOT NULL,
                origin CHAR(3) NOT NULL,
                destination CHAR(3) NOT NULL,
                departure_date DATE NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                expires_at TIMESTAMPTZ NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_flight_offers_owner ON flight_search_offers(user_id, expires_at)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS flight_quotes (
                id UUID PRIMARY KEY,
                user_id UUID NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
                offer_json JSONB NOT NULL,
                total_amount NUMERIC(12,2) NOT NULL,
                currency VARCHAR(3) NOT NULL,
                expires_at TIMESTAMPTZ NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_flight_quotes_owner ON flight_quotes(user_id, expires_at)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS flight_bookings (
                id UUID PRIMARY KEY,
                user_id UUID NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
                amadeus_order_id VARCHAR(120) NOT NULL,
                pnr VARCHAR(30),
                status VARCHAR(40) NOT NULL DEFAULT 'TEST_ORDER_CREATED',
                origin CHAR(3) NOT NULL,
                destination CHAR(3) NOT NULL,
                departure_date DATE NOT NULL,
                total_amount NUMERIC(12,2) NOT NULL,
                currency VARCHAR(3) NOT NULL,
                passengers JSONB NOT NULL,
                provider_response JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                UNIQUE(user_id, amadeus_order_id)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_flight_bookings_owner ON flight_bookings(user_id, created_at DESC)")


def save_search_offers(user_id: str, offers: list[dict[str, Any]], origin: str, destination: str, departure_date) -> list[str]:
    ids = []
    with get_connection() as conn:
        for offer in offers:
            ref = uuid.uuid4()
            conn.execute("""
                INSERT INTO flight_search_offers
                (id,user_id,offer_json,origin,destination,departure_date,expires_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
            """, (ref, uuid.UUID(user_id), Jsonb(offer), origin, destination,
                  departure_date, datetime.now(timezone.utc) + timedelta(minutes=15)))
            ids.append(str(ref))
    return ids


def get_search_offer(user_id: str, offer_ref: str):
    try:
        ref = uuid.UUID(offer_ref)
    except (ValueError, TypeError):
        return None
    with get_connection() as conn:
        return conn.execute("""
            SELECT offer_json,origin,destination,departure_date
            FROM flight_search_offers
            WHERE id=%s AND user_id=%s AND expires_at > NOW()
        """, (ref, uuid.UUID(user_id))).fetchone()


def save_quote(user_id: str, priced_offer: dict[str, Any], origin: str, destination: str, departure_date) -> str:
    quote_id = uuid.uuid4()
    price = priced_offer.get("price", {})
    total = price.get("grandTotal") or price.get("total")
    currency = price.get("currency", "INR")
    if total is None:
        raise ValueError("Amadeus price response did not include a total amount.")
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO flight_quotes (id,user_id,offer_json,total_amount,currency,expires_at)
            VALUES (%s,%s,%s,%s,%s,%s)
        """, (quote_id, uuid.UUID(user_id), Jsonb({
            "offer": priced_offer, "origin": origin, "destination": destination,
            "departure_date": departure_date.isoformat()
        }), total, currency, datetime.now(timezone.utc) + timedelta(minutes=10)))
    return str(quote_id)


def get_quote(user_id: str, quote_id: str):
    try:
        ref = uuid.UUID(quote_id)
    except (ValueError, TypeError):
        return None
    with get_connection() as conn:
        return conn.execute("""
            SELECT offer_json,total_amount,currency
            FROM flight_quotes WHERE id=%s AND user_id=%s AND expires_at > NOW()
        """, (ref, uuid.UUID(user_id))).fetchone()


def save_booking(user_id: str, order_id: str, pnr: str | None, origin: str, destination: str,
                 departure_date, amount, currency: str, passengers: list[dict[str, Any]], response: dict[str, Any]) -> dict[str, Any]:
    booking_id = uuid.uuid4()
    with get_connection() as conn:
        row = conn.execute("""
            INSERT INTO flight_bookings
            (id,user_id,amadeus_order_id,pnr,status,origin,destination,departure_date,total_amount,currency,passengers,provider_response)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            RETURNING id,amadeus_order_id,pnr,status,origin,destination,departure_date,total_amount,currency,created_at
        """, (booking_id, uuid.UUID(user_id), order_id, pnr, "TEST_ORDER_CREATED", origin,
              destination, departure_date, amount, currency, Jsonb(passengers), Jsonb(response))).fetchone()
    return _public_booking(row)


def list_bookings(user_id: str) -> list[dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT id,amadeus_order_id,pnr,status,origin,destination,departure_date,total_amount,currency,created_at
            FROM flight_bookings WHERE user_id=%s ORDER BY created_at DESC
        """, (uuid.UUID(user_id),)).fetchall()
    return [_public_booking(row) for row in rows]


def get_booking(user_id: str, booking_id: str):
    try:
        ref = uuid.UUID(booking_id)
    except (ValueError, TypeError):
        return None
    with get_connection() as conn:
        row = conn.execute("""
            SELECT id,amadeus_order_id,pnr,status,origin,destination,departure_date,total_amount,currency,passengers,created_at
            FROM flight_bookings WHERE id=%s AND user_id=%s
        """, (ref, uuid.UUID(user_id))).fetchone()
    if not row:
        return None
    item = _public_booking(row)
    item["passengers"] = row["passengers"]
    return item


def update_booking_provider_data(user_id: str, order_id: str, response: dict[str, Any], status: str, pnr: str | None):
    with get_connection() as conn:
        conn.execute("""
            UPDATE flight_bookings SET provider_response=%s,status=%s,pnr=COALESCE(%s,pnr),updated_at=NOW()
            WHERE user_id=%s AND amadeus_order_id=%s
        """, (Jsonb(response), status, pnr, uuid.UUID(user_id), order_id))


def _public_booking(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]), "amadeus_order_id": row["amadeus_order_id"],
        "pnr": row.get("pnr"), "status": row["status"], "origin": row["origin"].strip(),
        "destination": row["destination"].strip(), "departure_date": row["departure_date"].isoformat(),
        "total_amount": str(row["total_amount"]), "currency": row["currency"],
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
    }

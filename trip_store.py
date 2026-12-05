"""PostgreSQL persistence for user profiles and saved travel plans."""
from __future__ import annotations

import uuid
from typing import Any

from psycopg.types.json import Jsonb

from auth import get_connection


def init_trip_db() -> None:
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_trips (
                id UUID PRIMARY KEY,
                user_id UUID NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
                title VARCHAR(120) NOT NULL,
                user_query VARCHAR(500) NOT NULL,
                thread_id VARCHAR(180),
                result JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_user_trips_owner_created ON user_trips(user_id, created_at DESC)"
        )


def save_trip(user_id: str, title: str, user_query: str, thread_id: str | None, result: dict[str, Any]) -> dict[str, Any]:
    trip_id = uuid.uuid4()
    with get_connection() as conn:
        row = conn.execute(
            """
            INSERT INTO user_trips (id, user_id, title, user_query, thread_id, result)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id, title, user_query, thread_id, created_at, updated_at
            """,
            (trip_id, uuid.UUID(user_id), title.strip(), user_query.strip(), thread_id, Jsonb(result)),
        ).fetchone()
    return _trip_public(row)


def list_trips(user_id: str) -> list[dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT id, title, user_query, thread_id, created_at, updated_at
               FROM user_trips WHERE user_id = %s ORDER BY created_at DESC""",
            (uuid.UUID(user_id),),
        ).fetchall()
    return [_trip_public(row) for row in rows]


def get_trip(user_id: str, trip_id: str) -> dict[str, Any] | None:
    try:
        trip_uuid = uuid.UUID(trip_id)
        owner_uuid = uuid.UUID(user_id)
    except (ValueError, TypeError):
        return None
    with get_connection() as conn:
        row = conn.execute(
            """SELECT id, title, user_query, thread_id, result, created_at, updated_at
               FROM user_trips WHERE id = %s AND user_id = %s""",
            (trip_uuid, owner_uuid),
        ).fetchone()
    if not row:
        return None
    item = _trip_public(row)
    item["result"] = row["result"]
    return item


def delete_trip(user_id: str, trip_id: str) -> bool:
    try:
        trip_uuid = uuid.UUID(trip_id)
        owner_uuid = uuid.UUID(user_id)
    except (ValueError, TypeError):
        return False
    with get_connection() as conn:
        cursor = conn.execute(
            "DELETE FROM user_trips WHERE id = %s AND user_id = %s",
            (trip_uuid, owner_uuid),
        )
    return cursor.rowcount > 0


def _trip_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "title": row["title"],
        "user_query": row["user_query"],
        "thread_id": row.get("thread_id"),
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
        "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
    }

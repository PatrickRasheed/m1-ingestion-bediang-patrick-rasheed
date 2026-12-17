import os
import uuid
from datetime import datetime

from dotenv import load_dotenv
import psycopg

from ingest import db, store


PG_CONNECTOR_NAME = "pg_commandes"


def connect_postgres():
    load_dotenv()
    required = ("PG_HOST", "PG_DATABASE", "PG_USER")
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise RuntimeError("Variables PostgreSQL manquantes : " + ", ".join(missing))

    return psycopg.connect(
        host=os.environ["PG_HOST"],
        port=int(os.getenv("PG_PORT", "5432")),
        dbname=os.environ["PG_DATABASE"],
        user=os.environ["PG_USER"],
        password=os.getenv("PG_PASSWORD", ""),
    )


def fetch_between(start: datetime, end: datetime) -> list[dict]:
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("start et end doivent inclure un fuseau horaire")
    if start >= end:
        raise ValueError("start doit précéder end")

    rows_out = []
    last_updated_at = None
    last_id = None

    with connect_postgres() as connection:
        with connection.cursor() as cursor:
            while True:
                if last_updated_at is None:
                    cursor.execute(
                        """
                        SELECT id, client_id, status, amount, updated_at
                        FROM commandes
                        WHERE updated_at >= %s AND updated_at < %s
                        ORDER BY updated_at, id
                        LIMIT 500
                        """,
                        [start, end],
                    )
                else:
                    cursor.execute(
                        """
                        SELECT id, client_id, status, amount, updated_at
                        FROM commandes
                        WHERE updated_at >= %s AND updated_at < %s
                          AND (updated_at, id) > (%s, %s)
                        ORDER BY updated_at, id
                        LIMIT 500
                        """,
                        [start, end, last_updated_at, last_id],
                    )
                rows = cursor.fetchall()
                if not rows:
                    break

                rows_out.extend(
                    {
                        "id": row[0],
                        "client_id": row[1],
                        "status": row[2],
                        "amount": str(row[3]) if row[3] is not None else None,
                        "updated_at": row[4].isoformat(timespec="microseconds"),
                    }
                    for row in rows
                )
                last_id, last_updated_at = rows[-1][0], rows[-1][4]

    return rows_out


def run() -> tuple[int, int, int, int]:
    load_dotenv()
    watermark = db.get_checkpoint(PG_CONNECTOR_NAME)
    if watermark is None:
        watermark = "1970-01-01 00:00:00+00"

    run_id = str(uuid.uuid4())
    db.start_run(run_id, "postgres_commandes")
    read = 0
    inserted = 0
    duplicates = 0
    rejected = 0

    with connect_postgres() as connection:
        with connection.cursor() as cursor:
            while True:
                cursor.execute(
                    """
                    SELECT id, client_id, status, amount, updated_at
                    FROM commandes
                    WHERE updated_at > %s
                    ORDER BY updated_at, id
                    LIMIT 500
                    """,
                    [watermark],
                )
                rows = cursor.fetchall()
                if not rows:
                    break

                payloads = [
                    {
                        "id": row[0],
                        "client_id": row[1],
                        "status": row[2],
                        "amount": str(row[3]) if row[3] is not None else None,
                        "updated_at": row[4].isoformat(timespec="microseconds"),
                    }
                    for row in rows
                ]
                read += len(payloads)
                page_inserted, page_duplicates, page_rejected = store.store_commandes(
                    payloads, run_id
                )
                inserted += page_inserted
                duplicates += page_duplicates
                rejected += page_rejected

                watermark = payloads[-1]["updated_at"]
                db.set_checkpoint(watermark, PG_CONNECTOR_NAME)

    db.finish_run(run_id, read, inserted, duplicates, rejected)
    print(
        f"run {run_id} : {read} lues, {inserted} insérées, "
        f"{duplicates} doublons, {rejected} rejetées"
    )
    return read, inserted, duplicates, rejected


if __name__ == "__main__":
    run()

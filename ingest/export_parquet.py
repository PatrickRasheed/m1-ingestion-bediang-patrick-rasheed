import os
import uuid
import tempfile
import json
from datetime import date

import boto3
import oracledb
import pyarrow as pa
import pyarrow.parquet as pq
from dotenv import load_dotenv

from ingest.db import connect


def export_commandes(day: date | None = None) -> str:
    load_dotenv()
    day = day or date.today()
    run_id = str(uuid.uuid4())

    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT payload
                FROM staging.commandes_raw
                WHERE TRUNC(updated_at) = :1
                ORDER BY commande_id, updated_at
                """,
                [day],
            )
            rows = cursor.fetchall()
    finally:
        connection.close()

    payloads = [
        json.loads(str(row[0])) if isinstance(row[0], (str, oracledb.LOB)) else row[0]
        for row in rows
    ]
    table = pa.Table.from_pylist(payloads)
    local_path = os.getenv(
        "PARQUET_LOCAL_PATH",
        os.path.join(tempfile.gettempdir(), f"commandes-{run_id}.parquet"),
    )
    pq.write_table(table, local_path, compression="snappy")

    client = boto3.client(
        "s3",
        endpoint_url=os.environ["MINIO_ENDPOINT"],
        aws_access_key_id=os.environ["MINIO_ACCESS_KEY"],
        aws_secret_access_key=os.environ["MINIO_SECRET_KEY"],
    )
    key = (
        f"staging/commandes_raw/dt={day.isoformat()}/"
        f"part-{run_id}.parquet"
    )
    client.upload_file(local_path, os.environ["MINIO_BUCKET"], key)
    print(f"{len(payloads)} lignes exportees vers {os.environ['MINIO_BUCKET']}/{key}")
    return key


if __name__ == "__main__":
    export_commandes()

import hashlib
import json

import oracledb

from ingest.db import connect


SOURCE = "github_issues"


def store_page(
    items: list[dict],
    run_id: str,
    endpoint: str,
) -> tuple[int, int]:
    connection = connect()
    inserted = 0
    duplicates = 0

    try:
        with connection.cursor() as cursor:
            for item in items:
                external_id = str(item["id"])
                payload = json.dumps(item, sort_keys=True, ensure_ascii=False)
                payload_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()

                try:
                    cursor.execute(
                        """
                        INSERT INTO github_issues_raw (
                            source, endpoint, external_id, run_id, payload, payload_hash
                        ) VALUES (:1, :2, :3, :4, :5, :6)
                        """,
                        [SOURCE, endpoint, external_id, run_id, payload, payload_hash],
                    )
                    inserted += 1
                except oracledb.IntegrityError as error:
                    if "ORA-00001" in str(error):
                        duplicates += 1
                    else:
                        raise
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    return inserted, duplicates

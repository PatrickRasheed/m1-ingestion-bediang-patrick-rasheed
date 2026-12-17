import hashlib
import json
from datetime import datetime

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


def validate_commande(row: dict) -> list[str]:
    reasons: list[str] = []
    commande_id = row.get("id")
    client_id = row.get("client_id")
    statut = row.get("status")
    montant = row.get("amount")
    updated_at = row.get("updated_at")

    if not isinstance(commande_id, int) or isinstance(commande_id, bool) or commande_id <= 0:
        reasons.append("id obligatoire et entier positif")
    if not isinstance(client_id, int) or isinstance(client_id, bool) or client_id <= 0:
        reasons.append("client_id obligatoire et entier positif")
    if statut not in {"nouvelle", "payee", "expediee", "livree", "annulee"}:
        reasons.append("status hors liste autorisee")
    try:
        montant_value = float(montant)
        if montant_value < 0:
            reasons.append("amount doit etre positif")
    except (TypeError, ValueError):
        reasons.append("amount doit etre numerique")
    if not isinstance(updated_at, (str, datetime)):
        reasons.append("updated_at doit etre une date")

    return reasons


def store_commandes(rows: list[dict], run_id: str) -> tuple[int, int, int]:
    connection = connect()
    inserted = 0
    duplicates = 0
    rejected = 0

    try:
        with connection.cursor() as cursor:
            for row in rows:
                payload = json.dumps(row, sort_keys=True, ensure_ascii=False, default=str)
                payload_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
                reasons = validate_commande(row)

                if reasons:
                    cursor.execute(
                        """
                        INSERT INTO staging.commandes_rejets (
                            run_id, commande_id, payload, reason
                        ) VALUES (:1, :2, :3, :4)
                        """,
                        [run_id, str(row.get("id", "")), payload, "; ".join(reasons)],
                    )
                    rejected += 1
                    continue

                try:
                    cursor.execute(
                        """
                        INSERT INTO staging.commandes_raw (
                            commande_id, payload, updated_at, run_id, payload_hash
                        ) VALUES (:1, :2,
                                  TO_TIMESTAMP_TZ(:3, 'YYYY-MM-DD HH24:MI:SS TZH:TZM'),
                                  :4, :5)
                        """,
                        [
                            int(row["id"]),
                            payload,
                            str(row["updated_at"]),
                            run_id,
                            payload_hash,
                        ],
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

    return inserted, duplicates, rejected

import hashlib
import json
from datetime import datetime
from decimal import Decimal, InvalidOperation

import oracledb

from ingest.db import connect


SOURCE = "github_issues"


def _parse_commande_updated_at(value: object) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        timestamp = value[:-1] + "+00:00" if value.endswith("Z") else value
        try:
            parsed = datetime.fromisoformat(timestamp)
        except ValueError:
            return None
    else:
        return None

    return parsed if parsed.utcoffset() is not None else None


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
        if isinstance(montant, bool):
            raise InvalidOperation
        montant_value = Decimal(str(montant))
        if not montant_value.is_finite() or montant_value <= 0:
            reasons.append("amount doit etre positif")
    except (InvalidOperation, TypeError, ValueError):
        reasons.append("amount doit etre numerique")
    if _parse_commande_updated_at(updated_at) is None:
        reasons.append("updated_at doit etre une date ISO avec fuseau horaire")

    return reasons


def partition_commandes(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    valid_rows = []
    rejected_rows = []
    for row in rows:
        reasons = validate_commande(row)
        if reasons:
            rejected_rows.append({"row": row, "reason": "; ".join(reasons)})
        else:
            valid_rows.append(row)
    return valid_rows, rejected_rows


def store_prevalidated_commandes(
    valid_rows: list[dict],
    rejected_rows: list[dict],
    run_id: str,
) -> tuple[int, int, int]:
    connection = connect()
    inserted = 0
    duplicates = 0

    try:
        with connection.cursor() as cursor:
            for rejected in rejected_rows:
                row = rejected["row"]
                payload = json.dumps(row, sort_keys=True, ensure_ascii=False, default=str)
                cursor.execute(
                    """
                    INSERT INTO staging.commandes_rejets (
                        run_id, commande_id, payload, reason
                    ) VALUES (:1, :2, :3, :4)
                    """,
                    [run_id, str(row.get("id", "")), payload, rejected["reason"]],
                )

            for row in valid_rows:
                payload = json.dumps(row, sort_keys=True, ensure_ascii=False, default=str)
                payload_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
                try:
                    updated_at = _parse_commande_updated_at(row["updated_at"])
                    cursor.execute(
                        """
                        INSERT INTO staging.commandes_raw (
                            commande_id, payload, updated_at, run_id, payload_hash
                        ) VALUES (:1, :2, :3, :4, :5)
                        """,
                        [
                            int(row["id"]),
                            payload,
                            updated_at,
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

    return inserted, duplicates, len(rejected_rows)


def store_commandes(rows: list[dict], run_id: str) -> tuple[int, int, int]:
    valid_rows, rejected_rows = partition_commandes(rows)
    return store_prevalidated_commandes(valid_rows, rejected_rows, run_id)

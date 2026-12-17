import os

import oracledb
from dotenv import load_dotenv


CONNECTOR_NAME = "github_issues"


def connect() -> oracledb.Connection:
    load_dotenv()
    required = ("DB_USER", "DB_PASSWORD", "DB_DSN")
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise RuntimeError("Variables d'environnement manquantes : " + ", ".join(missing))

    return oracledb.connect(
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        dsn=os.environ["DB_DSN"],
    )


def get_checkpoint(connector_name: str = CONNECTOR_NAME) -> str | None:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT cursor_value FROM checkpoints WHERE connector_name = :1",
                [connector_name],
            )
            row = cursor.fetchone()
        return row[0] if row else None
    finally:
        connection.close()


def set_checkpoint(cursor_value: str, connector_name: str = CONNECTOR_NAME) -> None:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                MERGE INTO checkpoints target
                USING (SELECT :1 AS connector_name, :2 AS cursor_value FROM dual) source
                ON (target.connector_name = source.connector_name)
                WHEN MATCHED THEN
                    UPDATE SET target.cursor_value = source.cursor_value,
                               target.updated_at = SYSTIMESTAMP
                WHEN NOT MATCHED THEN
                    INSERT (connector_name, cursor_value, updated_at)
                    VALUES (source.connector_name, source.cursor_value, SYSTIMESTAMP)
                """,
                [connector_name, cursor_value],
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def start_run(run_id: str, source: str) -> None:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                MERGE INTO staging.runs target
                USING (SELECT :1 AS run_id, :2 AS source FROM dual) source_row
                ON (target.run_id = source_row.run_id)
                WHEN NOT MATCHED THEN
                    INSERT (run_id, source)
                    VALUES (source_row.run_id, source_row.source)
                """,
                [run_id, source],
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def finish_run(
    run_id: str,
    lues: int,
    inserees: int,
    doublons: int,
    rejetees: int,
) -> None:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE staging.runs
                   SET lues = :1,
                       inserees = :2,
                       doublons = :3,
                       rejetees = :4,
                       finished_at = SYSTIMESTAMP
                 WHERE run_id = :5
                """,
                [lues, inserees, doublons, rejetees, run_id],
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

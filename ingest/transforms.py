import os
from pathlib import Path

import oracledb
from dotenv import load_dotenv


_TRANSFORM_FILES = {
    "integration": "transform_commandes_integration.sql",
    "mart": "transform_commandes_mart.sql",
}


def _connect_as(role: str) -> oracledb.Connection:
    load_dotenv()
    user_variable = f"DB_{role.upper()}_USER"
    password_variable = f"DB_{role.upper()}_PASSWORD"
    required = ("DB_DSN", user_variable, password_variable)
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise RuntimeError("Variables Oracle manquantes : " + ", ".join(missing))

    return oracledb.connect(
        user=os.environ[user_variable],
        password=os.environ[password_variable],
        dsn=os.environ["DB_DSN"],
    )


def _run_transform(role: str) -> int:
    load_dotenv()
    sql_directory = os.getenv("M1_DB_SQL_DIR", "").strip()
    if not sql_directory:
        raise RuntimeError("La variable M1_DB_SQL_DIR est obligatoire")

    sql_path = Path(sql_directory) / _TRANSFORM_FILES[role]
    if not sql_path.is_file():
        raise FileNotFoundError(f"Fichier SQL introuvable : {sql_path}")
    statements = [
        statement.strip()
        for statement in sql_path.read_text(encoding="utf-8").split(";")
        if statement.strip() and statement.strip().upper() != "COMMIT"
    ]
    if not statements:
        raise ValueError(f"Aucune instruction SQL dans {sql_path}")

    connection = _connect_as(role)
    try:
        with connection.cursor() as cursor:
            changed = 0
            for statement in statements:
                cursor.execute(statement)
                changed += cursor.rowcount
        connection.commit()
        return changed
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def run_integration() -> int:
    return _run_transform("integration")


def run_mart() -> int:
    return _run_transform("mart")

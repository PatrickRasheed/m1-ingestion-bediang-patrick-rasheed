import hashlib
import json
import os
import uuid
from pathlib import Path

import oracledb
import requests


SOURCE = "velib"
ENDPOINT = "https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole/station_status.json"


def load_env(path: str = ".env") -> None:
    env_path = Path(path)
    if not env_path.exists():
        return

    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if separator:
            os.environ.setdefault(key.strip(), value.strip())


def fetch() -> list[dict]:
    response = requests.get(ENDPOINT, timeout=10)
    response.raise_for_status()
    body = response.json()
    stations = body["data"]["stations"]
    if not isinstance(stations, list):
        raise ValueError("data.stations n'est pas une liste")
    return stations


def store(items: list[dict], run_id: str) -> tuple[int, int]:
    load_env()
    db_user = os.environ.get("DB_USER")
    db_password = os.environ.get("DB_PASSWORD")
    db_dsn = os.environ.get("DB_DSN")

    missing = [
        name
        for name, value in (
            ("DB_USER", db_user),
            ("DB_PASSWORD", db_password),
            ("DB_DSN", db_dsn),
        )
        if not value
    ]
    if missing:
        raise RuntimeError("Variables d'environnement manquantes : " + ", ".join(missing))

    connection = oracledb.connect(user=db_user, password=db_password, dsn=db_dsn)
    inserees = 0
    doublons = 0

    try:
        with connection.cursor() as cursor:
            for item in items:
                external_id = str(item["station_id"])
                raw = json.dumps(item, sort_keys=True, ensure_ascii=False)
                payload_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()

                try:
                    cursor.execute(
                        """
                        INSERT INTO velib_raw (
                            source, endpoint, external_id, run_id, payload, payload_hash
                        ) VALUES (:1, :2, :3, :4, :5, :6)
                        """,
                        [SOURCE, ENDPOINT, external_id, run_id, raw, payload_hash],
                    )
                    inserees += 1
                except oracledb.IntegrityError as error:
                    if "ORA-00001" in str(error):
                        doublons += 1
                    else:
                        raise

        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    return inserees, doublons


if __name__ == "__main__":
    run_id = str(uuid.uuid4())
    inserees, doublons = store(fetch(), run_id)
    print(f"run {run_id} : {inserees} insérées, {doublons} doublons")

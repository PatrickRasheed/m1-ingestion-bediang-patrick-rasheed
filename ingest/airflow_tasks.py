import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path


LOGGER = logging.getLogger(__name__)


def _variable(name: str, **kwargs):
    from airflow.sdk import Variable

    return Variable.get(name, **kwargs)


def _source_config(name: str) -> dict | None:
    sources = _variable("sources_config", deserialize_json=True)
    if not isinstance(sources, list) or not all(isinstance(item, str) for item in sources):
        raise ValueError("La Variable sources_config doit être une liste JSON de sources")
    if name not in sources:
        return None

    config = _variable(f"{name}_config", deserialize_json=True)
    if not isinstance(config, dict):
        raise ValueError(f"La Variable {name}_config doit être un objet JSON")
    if config.get("enabled", True) is not True:
        return None
    return config


def _interval(context: dict) -> tuple[datetime, datetime, Path]:
    start = context["data_interval_start"]
    end = context["data_interval_end"]
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("L'intervalle Airflow doit inclure un fuseau horaire")
    start = start.astimezone(timezone.utc)
    end = end.astimezone(timezone.utc)
    if start >= end:
        raise ValueError("L'intervalle Airflow est vide ou inversé")

    data_directory = Path(os.getenv("AIRFLOW_DATA_DIR", "/opt/airflow/data"))
    interval_directory = data_directory / start.strftime("%Y%m%dT%H%M%SZ")
    interval_directory.mkdir(parents=True, exist_ok=True)
    return start, end, interval_directory


def _write_rows(path: Path, rows: list[dict]) -> str:
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(rows, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    temporary_path.replace(path)
    return str(path)


def _read_rows(path: str) -> list[dict]:
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"Fichier d'extraction invalide : {path}")
    return rows


def _xcom_path(context: dict, task_id: str) -> str:
    result = context["ti"].xcom_pull(task_ids=task_id)
    if not isinstance(result, dict) or not isinstance(result.get("path"), str):
        raise RuntimeError(f"Chemin XCom manquant pour la tâche {task_id}")
    return result["path"]


def _simulate_failure() -> None:
    value = _variable("simulate_failure", default_var="false")
    if not isinstance(value, str) or value.lower() not in {"true", "false"}:
        raise ValueError("La Variable simulate_failure doit valoir true ou false")
    if value.lower() == "true":
        raise RuntimeError("Panne de démonstration : simulate_failure=true")


def oracle_ready(**context) -> bool:
    import oracledb

    from ingest.db import connect

    connection = None
    try:
        connection = connect()
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM dual")
            return cursor.fetchone() == (1,)
    except oracledb.Error as error:
        LOGGER.warning("Oracle indisponible pour le sensor : %s", error)
        return False
    finally:
        if connection is not None:
            connection.close()


def extract_postgres(**context) -> dict:
    from ingest import postgres_commandes

    config = _source_config("commandes")
    start, end, directory = _interval(context)
    rows = []
    if config is not None:
        _simulate_failure()
        rows = postgres_commandes.fetch_between(start, end)

    path = _write_rows(directory / "commandes.json", rows)
    LOGGER.info(
        "PostgreSQL intervalle start=%s end=%s lignes=%d",
        start.isoformat(),
        end.isoformat(),
        len(rows),
    )
    return {"path": path, "rows": len(rows)}


def extract_github(**context) -> dict:
    from ingest import github_issues

    config = _source_config("github_issues")
    start, end, directory = _interval(context)
    rows = []
    if config is not None:
        start_url = config.get("start_url") or os.getenv("GITHUB_START_URL", "").strip()
        rows = github_issues.fetch_between(start, end, start_url)

    path = _write_rows(directory / "github_issues.json", rows)
    LOGGER.info(
        "GitHub intervalle start=%s end=%s lignes=%d",
        start.isoformat(),
        end.isoformat(),
        len(rows),
    )
    return {"path": path, "rows": len(rows)}


def validate_commandes(**context) -> dict:
    from ingest.store import partition_commandes

    start, end, directory = _interval(context)
    rows = _read_rows(_xcom_path(context, "extract_postgres"))
    valid_rows, rejected_rows = partition_commandes(rows)
    valid_path = _write_rows(directory / "commandes_valides.json", valid_rows)
    rejected_path = _write_rows(directory / "commandes_rejetees.json", rejected_rows)
    return {
        "valid_path": valid_path,
        "rejected_path": rejected_path,
        "read": len(rows),
        "valid": len(valid_rows),
        "rejected": len(rejected_rows),
        "start": start.isoformat(),
        "end": end.isoformat(),
    }


def load_staging(**context) -> dict:
    from ingest import db, store

    validation = context["ti"].xcom_pull(task_ids="validate_commandes")
    if not isinstance(validation, dict):
        raise RuntimeError("Résultat de validation manquant")
    valid_rows = _read_rows(validation["valid_path"])
    rejected_rows = _read_rows(validation["rejected_path"])
    github_rows = _read_rows(_xcom_path(context, "extract_github"))
    run_id = context["run_id"]

    db.start_run(run_id, "airflow_pipeline")
    inserted, duplicates, rejected = store.store_prevalidated_commandes(
        valid_rows,
        rejected_rows,
        run_id,
    )
    github_inserted = 0
    github_duplicates = 0
    if github_rows:
        github_config = _source_config("github_issues")
        endpoint = (
            github_config.get("start_url")
            if github_config is not None
            else os.getenv("GITHUB_START_URL", "")
        )
        github_inserted, github_duplicates = store.store_page(
            github_rows,
            run_id,
            endpoint,
        )
    db.finish_run(run_id, validation["read"], inserted, duplicates, rejected)

    counts = {
        "commandes_read": validation["read"],
        "commandes_inserted": inserted,
        "commandes_duplicates": duplicates,
        "commandes_rejected": rejected,
        "github_issues_inserted": github_inserted,
        "github_issues_duplicates": github_duplicates,
    }
    LOGGER.info("Chargement staging : %s", counts)
    return counts


def branch_after_staging(**context) -> str:
    counts = context["ti"].xcom_pull(task_ids="load_staging")
    if not isinstance(counts, dict):
        raise RuntimeError("Compteurs de staging manquants")
    return "transform_integration" if counts["commandes_inserted"] else "nothing_to_load"


def transform_integration(**context) -> dict:
    from ingest.transforms import run_integration

    changed = run_integration()
    LOGGER.info("Integration : %d ligne(s) insérée(s) ou modifiée(s)", changed)
    return {"changed": changed}


def build_mart(**context) -> dict:
    from ingest.transforms import run_mart

    changed = run_mart()
    LOGGER.info("Mart : %d ligne(s) insérée(s) ou modifiée(s)", changed)
    return {"changed": changed}


def nothing_to_load(**context) -> None:
    LOGGER.info("Aucune nouvelle commande à charger ; intégration et mart inchangés")


def final_report(**context) -> None:
    task_instance = context["ti"]
    counts = task_instance.xcom_pull(task_ids="load_staging")
    integration = task_instance.xcom_pull(task_ids="transform_integration")
    mart = task_instance.xcom_pull(task_ids="build_mart")
    LOGGER.info(
        "Rapport final intervalle=%s..%s staging=%s integration=%s mart=%s",
        context["data_interval_start"].isoformat(),
        context["data_interval_end"].isoformat(),
        counts,
        integration,
        mart,
    )


def failure_alert(context: dict) -> None:
    task_instance = context["task_instance"]
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dag_id": task_instance.dag_id,
        "task_id": task_instance.task_id,
        "run_id": context["run_id"],
        "try_number": task_instance.try_number,
        "exception": str(context.get("exception", "unknown")),
    }
    alert_path = Path(os.getenv("AIRFLOW_DATA_DIR", "/opt/airflow/data")) / "alertes.log"
    alert_path.parent.mkdir(parents=True, exist_ok=True)
    with alert_path.open("a", encoding="utf-8") as alert_file:
        alert_file.write(json.dumps(record, ensure_ascii=False) + "\n")
    LOGGER.error("Échec Airflow : %s", record)

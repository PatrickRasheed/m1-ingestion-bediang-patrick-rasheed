from datetime import datetime, timedelta, timezone

from airflow.providers.standard.operators.python import (
    BranchPythonOperator,
    PythonOperator,
)
from airflow.providers.standard.sensors.python import PythonSensor
from airflow.sdk import DAG
from airflow.utils.trigger_rule import TriggerRule

from ingest import airflow_tasks


DEFAULT_ARGS = {
    "owner": "m1",
    "retries": 3,
    "retry_delay": timedelta(seconds=30),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=5),
    "execution_timeout": timedelta(minutes=20),
    "on_failure_callback": airflow_tasks.failure_alert,
}


with DAG(
    dag_id="pipeline_commandes",
    description="Extraction par intervalle, validation, staging, intégration et mart",
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    schedule="@daily",
    catchup=False,
    max_active_runs=1,
    dagrun_timeout=timedelta(minutes=90),
    default_args=DEFAULT_ARGS,
    tags=["m1", "commandes"],
) as dag:
    oracle_sensor = PythonSensor(
        task_id="oracle_sensor",
        python_callable=airflow_tasks.oracle_ready,
        mode="reschedule",
        poke_interval=60,
        timeout=600,
    )
    extract_postgres = PythonOperator(
        task_id="extract_postgres",
        python_callable=airflow_tasks.extract_postgres,
    )
    extract_github = PythonOperator(
        task_id="extract_github",
        python_callable=airflow_tasks.extract_github,
    )
    validate = PythonOperator(
        task_id="validate_commandes",
        python_callable=airflow_tasks.validate_commandes,
    )
    load_staging = PythonOperator(
        task_id="load_staging",
        python_callable=airflow_tasks.load_staging,
    )
    branch = BranchPythonOperator(
        task_id="branch_after_staging",
        python_callable=airflow_tasks.branch_after_staging,
    )
    integration = PythonOperator(
        task_id="transform_integration",
        python_callable=airflow_tasks.transform_integration,
    )
    mart = PythonOperator(
        task_id="build_mart",
        python_callable=airflow_tasks.build_mart,
    )
    no_data = PythonOperator(
        task_id="nothing_to_load",
        python_callable=airflow_tasks.nothing_to_load,
    )
    report = PythonOperator(
        task_id="final_report",
        python_callable=airflow_tasks.final_report,
        trigger_rule=TriggerRule.NONE_FAILED_MIN_ONE_SUCCESS,
    )

    oracle_sensor >> [extract_postgres, extract_github]
    extract_postgres >> validate >> load_staging
    extract_github >> load_staging
    load_staging >> branch
    branch >> [integration, no_data]
    integration >> mart >> report
    no_data >> report

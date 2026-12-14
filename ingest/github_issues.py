import logging
import os
import uuid

from dotenv import load_dotenv

from ingest import db, http, store


LOGGER = logging.getLogger(__name__)
CONNECTOR_NAME = db.CONNECTOR_NAME


def run() -> tuple[int, int]:
    load_dotenv()
    start_url = os.getenv("GITHUB_START_URL", "").strip()
    if not start_url:
        raise RuntimeError("La variable GITHUB_START_URL est obligatoire dans .env")

    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    cursor_value = db.get_checkpoint(CONNECTOR_NAME)
    if cursor_value is None:
        cursor_value = start_url
        db.set_checkpoint(cursor_value, CONNECTOR_NAME)

    run_id = str(uuid.uuid4())
    inserted_total = 0
    duplicate_total = 0

    while cursor_value:
        response = http.get_with_retry(cursor_value, headers)
        items = response.json()
        if not isinstance(items, list):
            raise ValueError("La réponse GitHub ne contient pas une liste d'issues")

        inserted, duplicates = store.store_page(items, run_id, response.url)
        next_url = response.links.get("next", {}).get("url")
        db.set_checkpoint(next_url or start_url, CONNECTOR_NAME)

        inserted_total += inserted
        duplicate_total += duplicates
        LOGGER.info(
            "page url=%s objets=%d quota_restant=%s inserees=%d doublons=%d",
            response.url,
            len(items),
            response.headers.get("X-RateLimit-Remaining", "n/a"),
            inserted,
            duplicates,
        )
        cursor_value = next_url

    print(
        f"run {run_id} : {inserted_total} insérées, "
        f"{duplicate_total} doublons"
    )
    return inserted_total, duplicate_total


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run()

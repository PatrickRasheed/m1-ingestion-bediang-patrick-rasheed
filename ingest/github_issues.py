import logging
import os
import uuid
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

from dotenv import load_dotenv

from ingest import db, http, store


LOGGER = logging.getLogger(__name__)
CONNECTOR_NAME = db.CONNECTOR_NAME


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("Les bornes d'intervalle doivent inclure un fuseau horaire")
    return value.astimezone(timezone.utc)


def _with_since(url: str, start: datetime) -> str:
    parts = urlsplit(url)
    query = parse_qs(parts.query, keep_blank_values=True)
    query["since"] = [_as_utc(start).isoformat(timespec="microseconds").replace("+00:00", "Z")]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query, doseq=True), parts.fragment))


def _parse_updated_at(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Une issue GitHub ne contient pas de date updated_at valide")
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as error:
        raise ValueError(f"Date updated_at GitHub invalide : {value}") from error
    if parsed.tzinfo is None:
        raise ValueError(f"Date updated_at GitHub sans fuseau horaire : {value}")
    return parsed.astimezone(timezone.utc)


def fetch_between(
    start: datetime,
    end: datetime,
    start_url: str | None = None,
) -> list[dict]:
    load_dotenv()
    start_utc = _as_utc(start)
    end_utc = _as_utc(end)
    if start_utc >= end_utc:
        raise ValueError("start doit précéder end")

    base_url = start_url or os.getenv("GITHUB_START_URL", "").strip()
    if not base_url:
        raise RuntimeError("La variable GITHUB_START_URL est obligatoire dans .env")

    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    cursor_value = _with_since(base_url, start_utc)
    matching_items = []
    while cursor_value:
        response = http.get_with_retry(cursor_value, headers)
        items = response.json()
        if not isinstance(items, list):
            raise ValueError("La réponse GitHub ne contient pas une liste d'issues")
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("Une issue GitHub n'est pas un objet JSON")
            updated_at = _parse_updated_at(item.get("updated_at"))
            if start_utc <= updated_at < end_utc:
                matching_items.append(item)
        cursor_value = response.links.get("next", {}).get("url")

    LOGGER.info(
        "GitHub intervalle start=%s end=%s issues=%d",
        start_utc.isoformat(),
        end_utc.isoformat(),
        len(matching_items),
    )
    return matching_items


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

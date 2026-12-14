import email.utils
import logging
import random
import time
from datetime import datetime, timezone

import requests


LOGGER = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
MAX_DELAY_SECONDS = 60.0
REQUEST_TIMEOUT_SECONDS = 15


def _retry_after_seconds(value: str) -> float | None:
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            retry_at = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())


def _backoff_seconds(attempt: int) -> float:
    return min(MAX_DELAY_SECONDS, random.uniform(0.0, 2 ** (attempt - 1)))


def get_with_retry(url: str, headers: dict[str, str]) -> requests.Response:
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS)
        except requests.RequestException:
            if attempt == MAX_ATTEMPTS:
                raise
            delay = _backoff_seconds(attempt)
            LOGGER.warning("Réseau en erreur; nouvelle tentative %d/%d dans %.1f s", attempt, MAX_ATTEMPTS, delay)
            time.sleep(delay)
            continue

        if response.status_code == 429 or 500 <= response.status_code <= 599:
            if attempt == MAX_ATTEMPTS:
                response.raise_for_status()
            retry_after = _retry_after_seconds(response.headers.get("Retry-After", ""))
            delay = min(MAX_DELAY_SECONDS, retry_after) if retry_after is not None else _backoff_seconds(attempt)
            LOGGER.warning(
                "HTTP %d; nouvelle tentative %d/%d dans %.1f s",
                response.status_code,
                attempt,
                MAX_ATTEMPTS,
                delay,
            )
            time.sleep(delay)
            continue

        if response.status_code >= 400:
            raise requests.HTTPError(
                f"Erreur API HTTP {response.status_code}: {response.text}",
                response=response,
            )
        return response

    raise RuntimeError("Nombre maximal de tentatives atteint")

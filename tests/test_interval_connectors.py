import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

from ingest import github_issues, postgres_commandes


class PostgresIntervalTests(unittest.TestCase):
    @patch("ingest.postgres_commandes.connect_postgres")
    def test_fetch_between_uses_half_open_interval_and_keyset_paging(self, connect):
        connection = MagicMock()
        cursor = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        connect.return_value.__enter__.return_value = connection

        start = datetime(2026, 12, 10, tzinfo=timezone.utc)
        end = start + timedelta(days=1)
        updated_at = start + timedelta(hours=4)
        cursor.fetchall.side_effect = [
            [(7, 3, "livree", 125, updated_at)],
            [],
        ]

        rows = postgres_commandes.fetch_between(start, end)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], 7)
        self.assertIn("updated_at >= %s AND updated_at < %s", cursor.execute.call_args_list[0].args[0])
        self.assertEqual(cursor.execute.call_args_list[0].args[1], [start, end])
        self.assertIn("(updated_at, id) > (%s, %s)", cursor.execute.call_args_list[1].args[0])
        self.assertEqual(
            cursor.execute.call_args_list[1].args[1],
            [start, end, updated_at, 7],
        )

    def test_fetch_between_rejects_naive_or_empty_intervals(self):
        start = datetime(2026, 12, 10)
        with self.assertRaises(ValueError):
            postgres_commandes.fetch_between(start, start + timedelta(days=1))
        with self.assertRaises(ValueError):
            postgres_commandes.fetch_between(
                start.replace(tzinfo=timezone.utc),
                start.replace(tzinfo=timezone.utc),
            )


class GitHubIntervalTests(unittest.TestCase):
    @patch.dict("os.environ", {"GITHUB_TOKEN": ""})
    @patch("ingest.github_issues.http.get_with_retry")
    def test_fetch_between_sends_since_and_filters_exclusive_end(self, get_page):
        start = datetime(2026, 12, 10, tzinfo=timezone.utc)
        end = start + timedelta(days=1)
        get_page.return_value = SimpleNamespace(
            links={},
            json=lambda: [
                {"id": 1, "updated_at": "2026-12-10T00:00:00Z"},
                {"id": 2, "updated_at": "2026-12-10T12:00:00Z"},
                {"id": 3, "updated_at": "2026-12-11T00:00:00Z"},
            ],
        )

        rows = github_issues.fetch_between(
            start,
            end,
            "https://api.github.com/repos/example/project/issues?state=all",
        )

        self.assertEqual([row["id"] for row in rows], [1, 2])
        request_url = get_page.call_args.args[0]
        self.assertEqual(
            parse_qs(urlsplit(request_url).query)["since"],
            ["2026-12-10T00:00:00.000000Z"],
        )


if __name__ == "__main__":
    unittest.main()

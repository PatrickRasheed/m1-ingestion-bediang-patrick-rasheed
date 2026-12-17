import unittest
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import patch

from ingest.store import store_commandes, validate_commande


class PaginationAndValidationTests(unittest.TestCase):
    @patch("ingest.github_issues.store.store_page")
    @patch("ingest.github_issues.http.get_with_retry")
    @patch("ingest.github_issues.db.set_checkpoint")
    @patch("ingest.github_issues.db.get_checkpoint")
    def test_pagination_stops_when_no_next(
        self, get_checkpoint, set_checkpoint, get_page, store_page
    ):
        from types import SimpleNamespace
        from ingest import github_issues
        import os

        start = "https://api.github.com/repos/example/project/issues"
        os.environ["GITHUB_START_URL"] = start
        get_checkpoint.return_value = start
        get_page.side_effect = [
            SimpleNamespace(
                url=start,
                links={"next": {"url": start + "?page=2"}},
                headers={},
                json=lambda: [{"id": 1}],
            ),
            SimpleNamespace(
                url=start + "?page=2",
                links={},
                headers={},
                json=lambda: [{"id": 2}],
            ),
        ]
        store_page.return_value = (1, 0)

        result = github_issues.run()

        self.assertEqual(result, (2, 0))
        self.assertEqual(get_page.call_count, 2)

    def test_validation_rejects_bad_status_and_negative_amount(self):
        reasons = validate_commande({
            "id": 1,
            "client_id": 2,
            "status": "inconnue",
            "amount": "-1",
            "updated_at": "2026-01-01T00:00:00+00:00",
        })
        self.assertTrue(any("status" in reason for reason in reasons))
        self.assertTrue(any("positif" in reason for reason in reasons))

    def test_validation_rejects_non_positive_or_non_finite_amounts(self):
        for amount in (0, "NaN", "Infinity", True):
            with self.subTest(amount=amount):
                reasons = validate_commande({
                    "id": 1,
                    "client_id": 2,
                    "status": "livree",
                    "amount": amount,
                    "updated_at": "2026-01-01T00:00:00+00:00",
                })
                self.assertTrue(any("amount" in reason for reason in reasons))

    def test_validation_requires_a_parseable_timezone_aware_timestamp(self):
        for updated_at in ("not-a-date", "2026-01-01T00:00:00"):
            with self.subTest(updated_at=updated_at):
                reasons = validate_commande({
                    "id": 1,
                    "client_id": 2,
                    "status": "livree",
                    "amount": Decimal("12.50"),
                    "updated_at": updated_at,
                })
                self.assertTrue(any("updated_at" in reason for reason in reasons))

    @patch("ingest.store.connect")
    def test_invalid_input_is_written_to_rejections_before_staging(self, connect):
        from unittest.mock import MagicMock

        connection = MagicMock()
        cursor = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        connect.return_value = connection

        result = store_commandes(
            [{
                "id": 1,
                "client_id": 2,
                "status": "incorrect",
                "amount": 12,
                "updated_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
            }],
            "run-test",
        )

        self.assertEqual(result, (0, 0, 1))
        cursor.execute.assert_called_once()
        self.assertIn("INSERT INTO staging.commandes_rejets", cursor.execute.call_args.args[0])
        connection.commit.assert_called_once()

    @patch("ingest.store.connect")
    def test_valid_input_is_staged_with_a_timezone_aware_datetime(self, connect):
        from unittest.mock import MagicMock

        connection = MagicMock()
        cursor = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        connect.return_value = connection
        updated_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

        result = store_commandes(
            [{
                "id": 1,
                "client_id": 2,
                "status": "livree",
                "amount": Decimal("12.50"),
                "updated_at": updated_at.isoformat(),
            }],
            "run-test",
        )

        self.assertEqual(result, (1, 0, 0))
        self.assertIn("INSERT INTO staging.commandes_raw", cursor.execute.call_args.args[0])
        self.assertEqual(cursor.execute.call_args.args[1][2], updated_at)
        connection.commit.assert_called_once()


if __name__ == "__main__":
    unittest.main()

import unittest
from unittest.mock import patch

from ingest.store import validate_commande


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


if __name__ == "__main__":
    unittest.main()

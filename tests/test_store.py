import unittest
from unittest.mock import MagicMock, patch

import oracledb

from ingest.store import store_page


class StorePageTests(unittest.TestCase):
    @patch("ingest.store.connect")
    def test_commits_page_and_counts_unique_violations_as_duplicates(self, connect):
        connection = MagicMock()
        cursor = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        connect.return_value = connection
        cursor.execute.side_effect = [
            oracledb.IntegrityError("ORA-00001: unique constraint violated"),
            None,
        ]

        inserted, duplicates = store_page(
            [{"id": 10, "title": "first"}, {"id": 11, "title": "second"}],
            "run-1",
            "https://api.github.com/issues?page=1",
        )

        self.assertEqual((inserted, duplicates), (1, 1))
        connection.cursor.assert_called_once()
        connection.commit.assert_called_once()
        connection.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()

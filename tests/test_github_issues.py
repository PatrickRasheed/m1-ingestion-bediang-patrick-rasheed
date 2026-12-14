import os
import unittest
from types import SimpleNamespace
from unittest.mock import call, patch

import requests

from ingest import github_issues


def make_page(url: str, items: list[dict], next_url: str | None = None):
    links = {"next": {"url": next_url}} if next_url else {}
    return SimpleNamespace(
        url=url,
        links=links,
        headers={"X-RateLimit-Remaining": "42"},
        json=lambda: items,
    )


class GitHubIssuesResumeTests(unittest.TestCase):
    @patch("ingest.github_issues.store.store_page")
    @patch("ingest.github_issues.http.get_with_retry")
    @patch("ingest.github_issues.db.set_checkpoint")
    @patch("ingest.github_issues.db.get_checkpoint")
    def test_resumes_from_saved_next_page_and_resets_after_completion(
        self, get_checkpoint, set_checkpoint, get_page, store_page
    ):
        start_url = "https://api.github.com/repos/example/project/issues?per_page=100"
        second_url = start_url + "&page=2"
        os.environ["GITHUB_START_URL"] = start_url
        os.environ.pop("GITHUB_TOKEN", None)
        get_checkpoint.return_value = None
        get_page.side_effect = [
            make_page(start_url, [{"id": 1}], second_url),
            requests.ConnectionError("network disconnected"),
        ]
        store_page.return_value = (1, 0)

        with self.assertRaises(requests.ConnectionError):
            github_issues.run()

        self.assertEqual(
            set_checkpoint.call_args_list,
            [call(start_url, "github_issues"), call(second_url, "github_issues")],
        )
        store_page.assert_called_once_with([{"id": 1}], unittest.mock.ANY, start_url)

        get_checkpoint.return_value = second_url
        get_page.side_effect = [make_page(second_url, [{"id": 2}])]
        set_checkpoint.reset_mock()
        get_page.reset_mock()
        store_page.reset_mock()
        store_page.return_value = (0, 0)

        result = github_issues.run()

        self.assertEqual(result, (0, 0))
        get_page.assert_called_once_with(second_url, {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        set_checkpoint.assert_called_once_with(start_url, "github_issues")
        store_page.assert_called_once_with([{"id": 2}], unittest.mock.ANY, second_url)


if __name__ == "__main__":
    unittest.main()

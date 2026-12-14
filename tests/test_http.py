import unittest
from unittest.mock import patch

import requests

from ingest.http import get_with_retry


def make_response(status: int, body: str = "", headers: dict | None = None) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = body.encode("utf-8")
    response.headers.update(headers or {})
    response.url = "https://api.github.com/test"
    return response


class GetWithRetryTests(unittest.TestCase):
    @patch("ingest.http.time.sleep")
    @patch("ingest.http.requests.get")
    def test_retries_429_using_retry_after(self, mock_get, mock_sleep):
        mock_get.side_effect = [
            make_response(429, "rate limited", {"Retry-After": "2"}),
            make_response(200, "[]"),
        ]

        response = get_with_retry("https://api.github.com/test", {})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_get.call_count, 2)
        mock_sleep.assert_called_once_with(2.0)

    @patch("ingest.http.time.sleep")
    @patch("ingest.http.requests.get")
    def test_does_not_retry_other_client_errors(self, mock_get, mock_sleep):
        mock_get.return_value = make_response(404, "Not Found")

        with self.assertRaisesRegex(requests.HTTPError, "HTTP 404: Not Found"):
            get_with_retry("https://api.github.com/test", {})

        mock_get.assert_called_once()
        mock_sleep.assert_not_called()

    @patch("ingest.http.time.sleep")
    @patch("ingest.http.requests.get")
    def test_retries_network_errors(self, mock_get, mock_sleep):
        mock_get.side_effect = [
            requests.ConnectionError("offline"),
            make_response(200, "[]"),
        ]

        response = get_with_retry("https://api.github.com/test", {})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_get.call_count, 2)
        mock_sleep.assert_called_once()

    @patch("ingest.http.time.sleep")
    @patch("ingest.http.requests.get")
    def test_stops_after_five_server_error_attempts_and_caps_backoff(
        self, mock_get, mock_sleep
    ):
        mock_get.return_value = make_response(503, "unavailable")

        with patch("ingest.http.random.uniform", return_value=60.0):
            with self.assertRaises(requests.HTTPError):
                get_with_retry("https://api.github.com/test", {})

        self.assertEqual(mock_get.call_count, 5)
        self.assertEqual(mock_sleep.call_count, 4)
        self.assertTrue(all(call.args[0] <= 60 for call in mock_sleep.call_args_list))


if __name__ == "__main__":
    unittest.main()

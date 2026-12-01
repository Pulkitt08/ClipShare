import io
import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("AZURE_STORAGE_ACCOUNT", "clipsharetest")

from app import app


class ClipShareTests(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_health(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok"})

    @patch("app.container")
    def test_feed_shows_video_title(self, storage):
        storage.list_blobs.return_value = [
            SimpleNamespace(
                name="sample.mp4",
                last_modified=datetime.now(timezone.utc),
                metadata={"title": "Coursework test clip"},
            )
        ]
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Coursework test clip", response.data)

    @patch("app.container")
    def test_rejects_non_mp4(self, storage):
        response = self.client.post(
            "/upload", data={"video": (io.BytesIO(b"test"), "notes.txt")}
        )
        self.assertEqual(response.status_code, 400)
        storage.get_blob_client.assert_not_called()
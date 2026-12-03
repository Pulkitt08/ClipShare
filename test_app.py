import io
import json
import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

os.environ.setdefault("AZURE_STORAGE_ACCOUNT", "clipsharetest")

from app import app


class ClipShareTests(unittest.TestCase):
    def setUp(self):
        settings = patch.dict(app.config, {"TESTING": True, "SECRET_KEY": "test-key"})
        settings.start()
        self.addCleanup(settings.stop)
        self.client = app.test_client()
        with self.client.session_transaction() as browser:
            browser["visitor"] = "visitor-one"
            browser["csrf"] = "test-token"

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

    @patch("app.container")
    def test_create_text_post(self, storage):
        response = self.client.post(
            "/upload",
            data={"title": "Hello", "caption": "Text post", "csrf": "test-token"},
            headers={"Accept": "application/json"},
        )
        self.assertEqual(response.status_code, 201)
        record = json.loads(storage.get_blob_client.return_value.upload_blob.call_args.args[0])
        self.assertEqual(record["title"], "Hello")
        self.assertEqual(record["owner"], "visitor-one")
        self.assertIsNone(record["video"])

    @patch("app.container")
    def test_video_post_is_saved_and_appears_with_actions(self, storage):
        response = self.client.post(
            "/upload",
            data={"title": "Demo video", "csrf": "test-token",
                  "video": (io.BytesIO(b"video sample"), "demo.mp4")},
        )
        self.assertEqual(response.status_code, 303)
        blob = storage.get_blob_client.return_value
        record = json.loads(blob.upload_blob.call_args.args[0])
        media_upload = blob.upload_blob.call_args_list[0]
        self.assertEqual(media_upload.kwargs["metadata"]["postid"], record["id"].replace("-", ""))

        blob.download_blob.return_value.readall.return_value = json.dumps(record).encode()
        storage.list_blobs.return_value = [
            SimpleNamespace(name=f"posts/{record['id'].replace('-', '')}.json", metadata={}),
            SimpleNamespace(name=record["video"], metadata=media_upload.kwargs["metadata"]),
        ]
        page = self.client.get("/").get_data(as_text=True)
        self.assertEqual(page.count("Demo video"), 1)
        self.assertIn(f"/posts/{record['id']}/reactions", page)
        self.assertIn(f"/posts/{record['id']}/delete", page)
        self.assertIn(f"/videos/{record['video']}", page)

    @patch("app.container")
    @patch("app.read_post")
    def test_change_and_remove_reaction(self, read_post, storage):
        post_id = uuid4()
        record = {"reactions": {"someone-else": "like"}}
        read_post.return_value = record, "etag-1"
        for reaction, remove in [("like", "0"), ("fire", "0"), ("fire", "1")]:
            response = self.client.post(
                f"/posts/{post_id}/reactions",
                data={"csrf": "test-token", "reaction": reaction, "remove": remove},
                headers={"Accept": "application/json"},
            )
            self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"counts": {"like": 1}, "selected": None})
        update = storage.get_blob_client.return_value.upload_blob.call_args
        self.assertEqual(update.kwargs["etag"], "etag-1")

    @patch("app.container")
    @patch("app.read_post")
    def test_delete_requires_correct_session_and_csrf(self, read_post, storage):
        post_id = uuid4()
        path = f"/posts/{post_id}/delete"
        read_post.return_value = {"owner": "other-visitor", "video": None}, "etag-1"
        self.assertEqual(self.client.post(path).status_code, 403)
        self.assertEqual(self.client.post(path, data={"csrf": "test-token"}).status_code, 403)
        blob = storage.get_blob_client.return_value
        blob.delete_blob.assert_not_called()

        read_post.return_value = {"owner": "visitor-one", "video": None}, "etag-1"
        self.assertEqual(self.client.post(path, data={"csrf": "test-token"}).status_code, 303)
        blob.delete_blob.assert_called_once_with()

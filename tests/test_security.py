import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app import webhook
from app.main import app


def client(ip="127.0.0.1", host="localhost:8000"):
    # Not used as a context manager, so startup (database, model) does not run.
    return TestClient(app, base_url=f"http://{host}", client=(ip, 5000))


class LocalOnlyTests(unittest.TestCase):
    def test_this_computer_is_allowed(self):
        self.assertEqual(client().get("/health").status_code, 200)
        self.assertEqual(client(ip="::ffff:127.0.0.1").get("/health").status_code, 200)

    def test_everyone_else_is_refused(self):
        self.assertEqual(client(ip="192.168.1.20").get("/health").status_code, 403)
        self.assertEqual(client(ip="172.17.0.2").get("/admin/").status_code, 403)
        self.assertEqual(client(host="evil.example").get("/health").status_code, 403)

    def test_other_websites_cannot_submit_forms(self):
        for headers in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):
            with self.subTest(headers=headers):
                response = client().post("/admin/kill-switch/toggle", headers=headers)
                self.assertEqual(response.status_code, 403)


class WebhookSecretTests(unittest.TestCase):
    def post(self, **headers):
        return client(ip="172.17.0.2").post(
            "/webhook/wicko2", json={"payload": {"id": None, "from": "1@c.us", "body": "hi"}}, headers=headers
        )

    def test_secret_is_required(self):
        with patch.object(webhook, "handle_incoming", AsyncMock()) as handler:
            with patch.object(webhook, "WEBHOOK_SECRET", None):
                self.assertEqual(self.post().status_code, 401)
            with patch.object(webhook, "WEBHOOK_SECRET", "right"):
                self.assertEqual(self.post().status_code, 401)
                self.assertEqual(self.post(**{"X-Webhook-Secret": "wrong"}).status_code, 401)
                handler.assert_not_called()
                self.assertEqual(self.post(**{"X-Webhook-Secret": "right"}).status_code, 200)
                handler.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()

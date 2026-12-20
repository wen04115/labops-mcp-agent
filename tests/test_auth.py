import json
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.auth import router as auth_router
from app.routes import router as chat_router
from mcp_servers import db


class AuthTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.old_db_path = os.environ.get("LABOPS_DB_PATH")
        os.environ["LABOPS_DB_PATH"] = str(Path(cls.tmp.name) / "labops.sqlite")
        with closing(db.connect()) as connection:
            db.reset_demo(connection)

    @classmethod
    def tearDownClass(cls):
        if cls.old_db_path is None:
            os.environ.pop("LABOPS_DB_PATH", None)
        else:
            os.environ["LABOPS_DB_PATH"] = cls.old_db_path
        cls.tmp.cleanup()

    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(auth_router)
        self.app.include_router(chat_router)

    async def request(self, method, path, **kwargs):
        transport = ASGITransport(app=self.app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, path, **kwargs)

    async def login(self, username="linxiao", password="LabOps@2026"):
        response = await self.request(
            "POST",
            "/api/auth/login",
            json={"username": username, "password": password},
        )
        return response

    async def test_login_returns_token_and_public_user(self):
        response = await self.login()
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["access_token"])
        self.assertEqual(data["token_type"], "bearer")
        self.assertEqual(data["user"]["id"], "u1")
        self.assertEqual(data["user"]["username"], "linxiao")
        self.assertNotIn("password_hash", data["user"])
        self.assertNotIn("LabOps@2026", response.text)

    async def test_wrong_password_and_unknown_user_are_rejected(self):
        wrong = await self.login(password="wrong-password")
        self.assertEqual(wrong.status_code, 401)
        unknown = await self.login(username="nobody")
        self.assertEqual(unknown.status_code, 401)

    async def test_me_requires_and_accepts_bearer_token(self):
        missing = await self.request("GET", "/api/auth/me")
        self.assertEqual(missing.status_code, 401)

        invalid = await self.request(
            "GET",
            "/api/auth/me",
            headers={"Authorization": "Bearer not-a-token"},
        )
        self.assertEqual(invalid.status_code, 401)

        login = await self.login()
        token = login.json()["access_token"]
        response = await self.request(
            "GET",
            "/api/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user"]["id"], "u1")
        self.assertNotIn("password_hash", response.text)

    async def test_login_events_are_audited_without_passwords(self):
        await self.login()
        await self.login(password="wrong-password")
        with closing(db.connect()) as connection:
            logs = db.list_audit_logs(connection, include_all=True, limit=200)

        actions = {item["action"] for item in logs}
        self.assertIn("auth.login_succeeded", actions)
        self.assertIn("auth.login_failed", actions)
        serialized = json.dumps(logs, ensure_ascii=False)
        self.assertNotIn("LabOps@2026", serialized)
        self.assertNotIn("wrong-password", serialized)

    async def test_chat_requires_bearer_token(self):
        response = await self.request(
            "POST",
            "/api/chat",
            json={"message": "你好", "user_id": "u1"},
        )
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()

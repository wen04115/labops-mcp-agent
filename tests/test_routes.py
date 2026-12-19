import unittest

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from app.graph import build_labops_graph
from app.routes import router


class ScriptedLLM:
    def __init__(self, responses):
        self.responses = list(responses)

    def bind_tools(self, tools):
        return self

    async def ainvoke(self, messages):
        return self.responses.pop(0)


class FakeTool:
    def __init__(self, name, handler, *, user_args=False):
        self.name = name
        self._handler = handler
        self.args = {"user_id": {}, "equipment_id": {}} if user_args else {"equipment_id": {}}
        self.calls = []

    async def ainvoke(self, args):
        self.calls.append(args)
        return self._handler(args)


def make_app(responses, tools):
    app = FastAPI()
    app.include_router(router)
    app.state.graph = build_labops_graph(
        tools,
        ScriptedLLM(responses),
        InMemorySaver(),
    )
    return app


class RouteTests(unittest.IsolatedAsyncioTestCase):
    async def request(self, app, method, path, **kwargs):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, path, **kwargs)

    async def test_chat_returns_completed_answer(self):
        app = make_app([AIMessage(content="你好，我是 LabOps。")], [])
        response = await self.request(app, "POST", "/api/chat", json={
            "message": "你好",
            "user_id": "u1",
        })
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "completed")
        self.assertEqual(data["assistant"], "你好，我是 LabOps。")
        self.assertIsNone(data["approval"])

    async def test_write_tool_is_approved_then_executed(self):
        tool = FakeTool(
            "create_booking",
            lambda args: '{"ok": true, "booking": {"id": "bk-1"}}',
            user_args=True,
        )
        app = make_app([
            AIMessage(
                content="准备预约。",
                tool_calls=[{
                    "name": "create_booking",
                    "args": {
                        "user_id": "u2",
                        "equipment_id": "eq-microscope",
                        "booking_date": "2026-12-20",
                        "start_time": "12:00",
                        "purpose": "测试",
                    },
                    "id": "call-1",
                }],
            ),
            AIMessage(content="预约已完成。"),
        ], [tool])

        response = await self.request(app, "POST", "/api/chat", json={
            "message": "帮我预约",
            "thread_id": "thread-a",
            "user_id": "u1",
        })
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "awaiting_approval")
        self.assertEqual(data["approval"]["tool_calls"][0]["args"]["user_id"], "u1")
        self.assertEqual(tool.calls, [])

        resumed = await self.request(
            app,
            "POST",
            "/api/chat/thread-a/resume",
            json={"approved": True},
        )
        self.assertEqual(resumed.status_code, 200)
        data = resumed.json()
        self.assertEqual(data["status"], "completed")
        self.assertEqual(data["assistant"], "预约已完成。")
        self.assertEqual(tool.calls[0]["user_id"], "u1")

    async def test_rejected_write_is_not_executed(self):
        tool = FakeTool(
            "create_booking",
            lambda args: '{"ok": true}',
            user_args=True,
        )
        app = make_app([
            AIMessage(
                content="准备预约。",
                tool_calls=[{
                    "name": "create_booking",
                    "args": {
                        "user_id": "u1",
                        "equipment_id": "eq-microscope",
                        "booking_date": "2026-12-20",
                        "start_time": "12:00",
                        "purpose": "测试",
                    },
                    "id": "call-1",
                }],
            ),
            AIMessage(content="已取消这次预约。"),
        ], [tool])
        await self.request(app, "POST", "/api/chat", json={
            "message": "帮我预约",
            "thread_id": "thread-b",
            "user_id": "u1",
        })
        response = await self.request(
            app,
            "POST",
            "/api/chat/thread-b/resume",
            json={"approved": False},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "completed")
        self.assertEqual(tool.calls, [])

    async def test_resume_without_pending_approval_is_rejected(self):
        app = make_app([AIMessage(content="普通回复")], [])
        response = await self.request(
            app,
            "POST",
            "/api/chat/missing/resume",
            json={"approved": True},
        )
        self.assertEqual(response.status_code, 409)

    async def test_stream_events_include_approval_and_then_completion(self):
        tool = FakeTool("create_booking", lambda args: '{"ok": true}', user_args=True)
        app = make_app([
            AIMessage(
                content="准备预约。",
                tool_calls=[{
                    "name": "create_booking",
                    "args": {
                        "user_id": "u1",
                        "equipment_id": "eq-microscope",
                        "booking_date": "2026-12-20",
                        "start_time": "12:00",
                        "purpose": "测试",
                    },
                    "id": "call-1",
                }],
            ),
            AIMessage(content="预约已完成。"),
        ], [tool])
        response = await self.request(app, "POST", "/api/chat/stream", json={
            "message": "帮我预约",
            "thread_id": "thread-stream",
            "user_id": "u1",
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertIn("event: approval_required", response.text)
        self.assertIn("event: agent", response.text)

        resumed = await self.request(
            app,
            "POST",
            "/api/chat/thread-stream/resume/stream",
            json={"approved": True},
        )
        self.assertEqual(resumed.status_code, 200)
        self.assertIn("event: tool", resumed.text)
        self.assertIn("event: snapshot", resumed.text)
        self.assertIn('"status": "completed"', resumed.text)
        self.assertEqual(tool.calls[0]["user_id"], "u1")


if __name__ == "__main__":
    unittest.main()

import unittest
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.graph import build_labops_graph


class ScriptedLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def bind_tools(self, tools):
        self.bound_tools = tools
        return self

    async def ainvoke(self, messages):
        self.calls.append(messages)
        if not self.responses:
            raise RuntimeError("no scripted response left")
        return self.responses.pop(0)


class FakeTool:
    def __init__(self, name: str, handler, *, user_args: bool = False):
        self.name = name
        self._handler = handler
        self.calls: list[dict] = []
        self.args = {"user_id": {}, "equipment_id": {}} if user_args else {"equipment_id": {}}

    async def ainvoke(self, args: dict):
        self.calls.append(args)
        return self._handler(args)


class GraphTests(unittest.IsolatedAsyncioTestCase):
    def config(self, thread_id: str):
        return {"configurable": {"thread_id": thread_id}}

    def build(self, responses, tools):
        return build_labops_graph(tools, ScriptedLLM(responses), InMemorySaver())

    async def test_safe_tool_runs_without_approval(self):
        def handler(args):
            return "设备列表：一个"

        tool = FakeTool("list_equipment", handler)
        graph = self.build([
            AIMessage(
                content="",
                tool_calls=[{"name": "list_equipment", "args": {}, "id": "call-1"}],
            ),
            AIMessage(content="查到一台设备。"),
        ], [tool])
        result = await graph.ainvoke(
            {"messages": [HumanMessage(content="看看设备")], "user_id": "u1"},
            self.config("safe"),
        )
        self.assertEqual(len(tool.calls), 1)
        self.assertEqual(result["messages"][-1].content, "查到一台设备。")
        tool_messages = [m for m in result["messages"] if isinstance(m, ToolMessage)]
        self.assertEqual(tool_messages[0].content, "设备列表：一个")

    async def test_dangerous_tool_waits_for_approval_and_uses_current_user(self):
        def handler(args):
            return '{"ok": true}'

        tool = FakeTool("create_booking", handler, user_args=True)
        graph = self.build([
            AIMessage(
                content="准备帮你预约。",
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
        config = self.config("approval")
        first = await graph.ainvoke(
            {"messages": [HumanMessage(content="预约设备")], "user_id": "u1"},
            config,
        )
        self.assertIn("__interrupt__", first)
        self.assertEqual(tool.calls, [])
        payload = first["__interrupt__"][0].value
        self.assertEqual(payload["tool_calls"][0]["args"]["user_id"], "u1")

        second = await graph.ainvoke(Command(resume=True), config)
        self.assertEqual(tool.calls[0]["user_id"], "u1")
        self.assertEqual(second["messages"][-1].content, "预约已完成。")
        self.assertEqual(second.get("approval"), None)

    async def test_rejected_tool_does_not_execute(self):
        def handler(args):
            return '{"ok": true}'

        tool = FakeTool("create_booking", handler, user_args=True)
        graph = self.build([
            AIMessage(
                content="准备帮你预约。",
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
            AIMessage(content="好的，已取消。"),
        ], [tool])
        config = self.config("reject")
        await graph.ainvoke(
            {"messages": [HumanMessage(content="预约设备")], "user_id": "u1"},
            config,
        )
        second = await graph.ainvoke(Command(resume=False), config)
        self.assertEqual(tool.calls, [])
        tool_messages = [m for m in second["messages"] if isinstance(m, ToolMessage)]
        self.assertTrue(tool_messages)
        self.assertEqual(tool_messages[0].status, "error")
        self.assertEqual(second["messages"][-1].content, "好的，已取消。")

    async def test_tool_failure_is_retried_once(self):
        attempts = 0

        def handler(args):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("temporary MCP failure")
            return "恢复后的结果"

        tool = FakeTool("list_equipment", handler)
        graph = self.build([
            AIMessage(
                content="",
                tool_calls=[{"name": "list_equipment", "args": {}, "id": "call-1"}],
            ),
            AIMessage(content="工具重试成功。"),
        ], [tool])
        result = await graph.ainvoke(
            {"messages": [HumanMessage(content="看看设备")], "user_id": "u1"},
            self.config("retry"),
        )
        self.assertEqual(len(tool.calls), 2)
        self.assertEqual(result["messages"][-1].content, "工具重试成功。")
        tool_messages = [m for m in result["messages"] if isinstance(m, ToolMessage)]
        self.assertEqual(tool_messages[0].content, "恢复后的结果")

    async def test_final_answer_without_tool_calls_ends(self):
        graph = self.build([AIMessage(content="你好，我可以帮你预约设备。")], [])
        result = await graph.ainvoke(
            {"messages": [HumanMessage(content="你好")], "user_id": "u1"},
            self.config("final"),
        )
        self.assertEqual(result["messages"][-1].content, "你好，我可以帮你预约设备。")


if __name__ == "__main__":
    unittest.main()

import tempfile
import unittest
from pathlib import Path

import aiosqlite
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from app.graph import build_labops_graph


class ScriptedLLM:
    def __init__(self, responses):
        self.responses = list(responses)

    def bind_tools(self, tools):
        return self

    async def ainvoke(self, messages):
        return self.responses.pop(0)


class FakeTool:
    def __init__(self, name, handler):
        self.name = name
        self._handler = handler
        self.calls = []
        self.args = {"user_id": {}, "equipment_id": {}}

    async def ainvoke(self, args):
        self.calls.append(args)
        return self._handler(args)


class PersistenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_pending_approval_survives_checkpointer_reopen(self):
        with tempfile.TemporaryDirectory() as temporary:
            checkpoint_path = Path(temporary) / "checkpoints.sqlite"
            tool = FakeTool(
                "create_booking",
                lambda args: '{"ok": true}',
            )
            config = {"configurable": {"thread_id": "persisted"}}

            connection = await aiosqlite.connect(checkpoint_path)
            saver = AsyncSqliteSaver(connection)
            await saver.setup()
            graph = build_labops_graph(
                [tool],
                ScriptedLLM([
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
                ]),
                saver,
            )
            first = await graph.ainvoke(
                {"messages": [HumanMessage(content="预约")], "user_id": "u1"},
                config,
            )
            self.assertIn("__interrupt__", first)
            self.assertEqual(tool.calls, [])
            await connection.close()

            connection = await aiosqlite.connect(checkpoint_path)
            saver2 = AsyncSqliteSaver(connection)
            await saver2.setup()
            graph2 = build_labops_graph(
                [tool],
                ScriptedLLM([AIMessage(content="预约已完成。")]),
                saver2,
            )
            second = await graph2.ainvoke(Command(resume=True), config)
            self.assertEqual(second["messages"][-1].content, "预约已完成。")
            self.assertEqual(len(tool.calls), 1)
            await connection.close()


if __name__ == "__main__":
    unittest.main()

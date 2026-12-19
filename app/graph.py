from __future__ import annotations

import asyncio
import json
import logging
from datetime import date
from typing import Annotated, Any, TypedDict

from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import interrupt

from app.config import CHAT_MODEL, DANGEROUS_TOOLS, OPENAI_BASE_URL

logger = logging.getLogger(__name__)


class LabOpsState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    user_id: str
    approval: bool | None


SYSTEM_PROMPT = """你是 LabOps，企业研发实验室的设备预约与安全审批助手。

当前用户 ID：{user_id}
当前日期：{today}

工作规则：
1. 只能依据工具返回的真实数据回答，不要编造设备、培训资质、预约号或可用时段。
2. 预约前必须先查设备信息、用户安全资质和可用时段；设备维护中或缺少资质时必须明确拒绝并解释原因。
3. create_booking、cancel_booking、reschedule_booking 是写操作。用户已经明确提出预约、取消或改期时，直接调用对应写工具；系统会自动暂停并请求人工审批，不需要你先在文字里征求确认，也不要在没有调用工具时声称“稍后审批”。调用前可以简短说明准备执行什么；工具真正返回成功前，不要说已经预约、取消或改期成功。
4. 预约固定为 2 小时，开始时间只能是 08:00、10:00、12:00、14:00、16:00、18:00；日期用 YYYY-MM-DD。
5. 用户没有给出日期时先询问；工具报错时解释原因并给替代方案。
6. 使用简洁中文回答。"""


def _message_text(message: AnyMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict):
                parts.append(str(block.get("text") or block))
            else:
                parts.append(str(block))
        return "\n".join(parts)
    return str(content)


def _tool_result_text(result: Any) -> str:
    if isinstance(result, str):
        return result
    if isinstance(result, list):
        parts = []
        for block in result:
            if isinstance(block, dict) and block.get("text") is not None:
                parts.append(str(block["text"]))
            else:
                parts.append(json.dumps(block, ensure_ascii=False))
        return "\n".join(parts)
    if isinstance(result, dict):
        return json.dumps(result, ensure_ascii=False)
    return str(result)


def _last_tool_calls(state: LabOpsState) -> list[dict]:
    if not state["messages"]:
        return []
    last = state["messages"][-1]
    if isinstance(last, AIMessage):
        return list(last.tool_calls)
    return []


def _accepts_user_id(tool) -> bool:
    return "user_id" in getattr(tool, "args", {})


def _approval_payload(state: LabOpsState, tools_by_name: dict) -> dict:
    """Build a JSON-serialisable approval request with effective arguments."""
    last = state["messages"][-1]
    tool_calls = []
    for call in last.tool_calls:
        args = dict(call.get("args", {}))
        tool = tools_by_name.get(call["name"])
        if tool is not None and _accepts_user_id(tool):
            args["user_id"] = state.get("user_id", "u1")
        tool_calls.append({"name": call["name"], "args": args})
    return {
        "type": "approval_required",
        "user_id": state.get("user_id"),
        "message": _message_text(last),
        "tool_calls": tool_calls,
    }


async def _invoke_with_retry(tool, args: dict, attempts: int = 2):
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            return await tool.ainvoke(args)
        except Exception as exc:  # transport/tool failure
            last_error = exc
            logger.warning(
                "MCP tool %s failed on attempt %s: %s",
                tool.name,
                attempt + 1,
                exc,
            )
            if attempt + 1 < attempts:
                await asyncio.sleep(0.2)
    assert last_error is not None
    raise last_error


def build_labops_graph(tools, llm, checkpointer, *, dangerous_tools=None):
    dangerous = set(dangerous_tools or DANGEROUS_TOOLS)
    tools_by_name = {tool.name: tool for tool in tools}
    model = llm.bind_tools(tools)

    async def agent(state: LabOpsState):
        messages = [
            SystemMessage(
                content=SYSTEM_PROMPT.format(
                    user_id=state.get("user_id", "unknown"),
                    today=date.today().isoformat(),
                )
            ),
            *state["messages"],
        ]
        response = await model.ainvoke(messages)
        return {"messages": [response], "approval": None}

    def route_after_agent(state: LabOpsState):
        calls = _last_tool_calls(state)
        if not calls:
            return END
        if any(call["name"] in dangerous for call in calls):
            return "approval"
        return "tools"

    async def approval(state: LabOpsState):
        decision = interrupt(_approval_payload(state, tools_by_name))
        if isinstance(decision, dict):
            approved = bool(decision.get("approved"))
        else:
            approved = bool(decision)
        return {"approval": approved}

    def route_after_approval(state: LabOpsState):
        return "tools" if state.get("approval") else "rejected"

    async def rejected(state: LabOpsState):
        messages = [
            ToolMessage(
                content="用户拒绝了这次写操作，工具未执行。请向用户说明已取消，不要声称操作成功。",
                tool_call_id=call["id"],
                name=call["name"],
                status="error",
            )
            for call in _last_tool_calls(state)
        ]
        return {"messages": messages}

    async def tools(state: LabOpsState):
        messages: list[ToolMessage] = []
        for call in _last_tool_calls(state):
            tool = tools_by_name.get(call["name"])
            if tool is None:
                messages.append(
                    ToolMessage(
                        content=f"工具不存在：{call['name']}",
                        tool_call_id=call["id"],
                        name=call["name"],
                        status="error",
                    )
                )
                continue

            args = dict(call.get("args", {}))
            # 当前用户由服务端注入，允许模型传参但不信任模型传入的 user_id。
            if _accepts_user_id(tool):
                args["user_id"] = state.get("user_id", "u1")

            try:
                result = await _invoke_with_retry(tool, args)
                messages.append(
                    ToolMessage(
                        content=_tool_result_text(result),
                        tool_call_id=call["id"],
                        name=call["name"],
                    )
                )
            except Exception as exc:
                messages.append(
                    ToolMessage(
                        content=f"工具执行失败（已重试一次）：{type(exc).__name__}: {exc}",
                        tool_call_id=call["id"],
                        name=call["name"],
                        status="error",
                    )
                )
        return {"messages": messages}

    builder = StateGraph(LabOpsState)
    builder.add_node("agent", agent)
    builder.add_node("approval", approval)
    builder.add_node("rejected", rejected)
    builder.add_node("tools", tools)
    builder.add_edge(START, "agent")
    builder.add_conditional_edges(
        "agent",
        route_after_agent,
        {"approval": "approval", "tools": "tools", END: END},
    )
    builder.add_conditional_edges(
        "approval",
        route_after_approval,
        {"tools": "tools", "rejected": "rejected"},
    )
    builder.add_edge("rejected", "agent")
    builder.add_edge("tools", "agent")
    return builder.compile(checkpointer=checkpointer)


def create_chat_model() -> ChatOpenAI:
    return ChatOpenAI(
        model=CHAT_MODEL,
        temperature=0,
        base_url=OPENAI_BASE_URL,
        timeout=60,
        max_retries=1,
    )

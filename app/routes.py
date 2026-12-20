from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command
from pydantic import BaseModel, Field

from app import audit
from app.auth import get_current_user

router = APIRouter(prefix="/api")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    thread_id: str | None = Field(default=None, min_length=1, max_length=64)


class ResumeRequest(BaseModel):
    approved: bool


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                parts.append(str(block.get("text") or block))
            else:
                parts.append(str(block))
        return "\n".join(parts)
    return str(content)


def _serialize_message(message) -> dict:
    if isinstance(message, HumanMessage):
        return {"role": "user", "content": _content_text(message.content)}
    if isinstance(message, AIMessage):
        return {
            "role": "assistant",
            "content": _content_text(message.content),
            "tool_calls": message.tool_calls,
        }
    if isinstance(message, ToolMessage):
        return {
            "role": "tool",
            "name": message.name,
            "content": _content_text(message.content),
            "status": message.status,
            "tool_call_id": message.tool_call_id,
        }
    return {
        "role": message.type,
        "content": _content_text(getattr(message, "content", "")),
    }


def _serialize_messages(messages: list) -> list[dict]:
    return [_serialize_message(message) for message in messages]


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _log_approval_requested(
    user_id: str, thread_id: str, approval: dict | None
) -> None:
    if approval is None:
        return
    audit.log_event(
        action="approval.requested",
        actor_user_id=user_id,
        resource_type="approval",
        resource_id=thread_id,
        details={
            "tool_calls": approval.get("tool_calls", []),
            "message": approval.get("message", ""),
        },
        thread_id=thread_id,
    )


def _log_approval_decision(
    user_id: str, thread_id: str, approved: bool, approval: dict | None
) -> None:
    audit.log_event(
        action="approval.approved" if approved else "approval.rejected",
        actor_user_id=user_id,
        resource_type="approval",
        resource_id=thread_id,
        details={
            "approved": approved,
            "tool_calls": (approval or {}).get("tool_calls", []),
        },
        thread_id=thread_id,
    )


async def _stream_graph(
    graph,
    config: dict,
    graph_input,
    thread_id: str,
    actor_user_id: str | None = None,
):
    yield _sse("start", {"thread_id": thread_id, "status": "streaming"})
    try:
        async for update in graph.astream(
            graph_input,
            config,
            stream_mode="updates",
        ):
            if "__interrupt__" in update:
                for item in update["__interrupt__"]:
                    if actor_user_id:
                        _log_approval_requested(actor_user_id, thread_id, item.value)
                    yield _sse("approval_required", item.value)
                continue
            for node, values in update.items():
                for message in values.get("messages", []):
                    if isinstance(message, AIMessage):
                        yield _sse("agent", {"message": _serialize_message(message)})
                    elif isinstance(message, ToolMessage):
                        yield _sse("tool", {"message": _serialize_message(message)})
        snapshot = await _snapshot_response(graph, config, thread_id)
        yield _sse("snapshot", snapshot)
        yield _sse("done", {"status": snapshot["status"]})
    except Exception:
        yield _sse("error", {"message": "Agent 执行失败，请检查后端日志"})


async def _snapshot_response(graph, config: dict, thread_id: str) -> dict:
    state = await graph.aget_state(config)
    values = state.values or {}
    messages = values.get("messages", [])
    interrupts = getattr(state, "interrupts", ())
    approval = interrupts[0].value if interrupts else None
    assistant = ""
    for message in reversed(messages):
        if isinstance(message, AIMessage):
            assistant = _content_text(message.content)
            break
    return {
        "thread_id": thread_id,
        "user_id": values.get("user_id"),
        "status": "awaiting_approval" if approval is not None else "completed",
        "assistant": assistant,
        "approval": approval,
        "messages": _serialize_messages(messages),
    }


@router.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@router.post("/chat")
async def chat(
    payload: ChatRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
) -> dict:
    graph = request.app.state.graph
    thread_id = payload.thread_id or uuid4().hex
    user_id = current_user["id"]
    config = {"configurable": {"thread_id": thread_id}}

    state = await graph.aget_state(config)
    if getattr(state, "interrupts", ()):
        raise HTTPException(
            status_code=409,
            detail="当前会话有待审批操作，请先处理审批后再发新消息",
        )
    existing_user = (state.values or {}).get("user_id")
    if existing_user and existing_user != user_id:
        raise HTTPException(status_code=403, detail="无权访问该会话")

    try:
        await graph.ainvoke(
            {
                "messages": [HumanMessage(content=payload.message)],
                "user_id": user_id,
            },
            config,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail="Agent 执行失败，请检查模型或 MCP 服务日志",
        ) from exc
    snapshot = await _snapshot_response(graph, config, thread_id)
    if snapshot["status"] == "awaiting_approval":
        _log_approval_requested(user_id, thread_id, snapshot["approval"])
    return snapshot


@router.post("/chat/{thread_id}/resume")
async def resume(
    thread_id: str,
    payload: ResumeRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
) -> dict:
    graph = request.app.state.graph
    config = {"configurable": {"thread_id": thread_id}}
    state = await graph.aget_state(config)
    existing_user = (state.values or {}).get("user_id")
    if existing_user and existing_user != current_user["id"]:
        raise HTTPException(status_code=403, detail="无权访问该会话")
    interrupts = getattr(state, "interrupts", ())
    if not interrupts:
        raise HTTPException(status_code=409, detail="当前会话没有待审批操作")

    _log_approval_decision(
        current_user["id"], thread_id, payload.approved, interrupts[0].value
    )
    try:
        await graph.ainvoke(Command(resume=payload.approved), config)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail="审批恢复失败，请检查模型或 MCP 服务日志",
        ) from exc
    snapshot = await _snapshot_response(graph, config, thread_id)
    if snapshot["status"] == "awaiting_approval":
        _log_approval_requested(current_user["id"], thread_id, snapshot["approval"])
    return snapshot


STREAM_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
}


@router.post("/chat/stream")
async def chat_stream(
    payload: ChatRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
) -> StreamingResponse:
    graph = request.app.state.graph
    thread_id = payload.thread_id or uuid4().hex
    user_id = current_user["id"]
    config = {"configurable": {"thread_id": thread_id}}

    state = await graph.aget_state(config)
    if getattr(state, "interrupts", ()):
        raise HTTPException(
            status_code=409,
            detail="当前会话有待审批操作，请先处理审批后再发新消息",
        )
    existing_user = (state.values or {}).get("user_id")
    if existing_user and existing_user != user_id:
        raise HTTPException(status_code=403, detail="无权访问该会话")

    graph_input = {
        "messages": [HumanMessage(content=payload.message)],
        "user_id": user_id,
    }
    return StreamingResponse(
        _stream_graph(
            graph,
            config,
            graph_input,
            thread_id,
            actor_user_id=user_id,
        ),
        media_type="text/event-stream",
        headers=STREAM_HEADERS,
    )


@router.get("/audit-logs")
def audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: dict = Depends(get_current_user),
) -> dict:
    include_all = current_user["role"] == "EHS 安全管理员"
    return {
        "scope": "all" if include_all else "self",
        "logs": audit.read_logs(
            actor_user_id=current_user["id"],
            include_all=include_all,
            limit=limit,
        ),
    }


@router.post("/chat/{thread_id}/resume/stream")
async def resume_stream(
    thread_id: str,
    payload: ResumeRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
) -> StreamingResponse:
    graph = request.app.state.graph
    config = {"configurable": {"thread_id": thread_id}}
    state = await graph.aget_state(config)
    existing_user = (state.values or {}).get("user_id")
    if existing_user and existing_user != current_user["id"]:
        raise HTTPException(status_code=403, detail="无权访问该会话")
    interrupts = getattr(state, "interrupts", ())
    if not interrupts:
        raise HTTPException(status_code=409, detail="当前会话没有待审批操作")

    _log_approval_decision(
        current_user["id"], thread_id, payload.approved, interrupts[0].value
    )
    return StreamingResponse(
        _stream_graph(
            graph,
            config,
            Command(resume=payload.approved),
            thread_id,
            actor_user_id=current_user["id"],
        ),
        media_type="text/event-stream",
        headers=STREAM_HEADERS,
    )

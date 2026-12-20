from __future__ import annotations

from contextlib import asynccontextmanager, closing

import aiosqlite
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.auth import router as auth_router
from app.config import ROOT
from app.graph import build_labops_graph, create_chat_model
from app.mcp_client import load_mcp_tools
from app.routes import router
from mcp_servers import db

CHECKPOINT_DB = ROOT / "data" / "checkpoints.sqlite"


@asynccontextmanager
async def lifespan(app: FastAPI):
    CHECKPOINT_DB.parent.mkdir(parents=True, exist_ok=True)
    with closing(db.connect()) as connection:
        db.ensure_demo(connection)

    mcp_client, tools = await load_mcp_tools()
    checkpoint_connection = await aiosqlite.connect(CHECKPOINT_DB)
    try:
        checkpointer = AsyncSqliteSaver(checkpoint_connection)
        await checkpointer.setup()
        graph = build_labops_graph(tools, create_chat_model(), checkpointer)
        app.state.graph = graph
        app.state.tools = tools
        app.state.mcp_client = mcp_client
        app.state.checkpoint_connection = checkpoint_connection
        yield
    finally:
        await checkpoint_connection.close()


app = FastAPI(
    title="LabOps MCP Agent",
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5174",
        "http://127.0.0.1:5174",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth_router)
app.include_router(router)

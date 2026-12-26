"""Run locally with python -m uvicorn examples.fastapi_memory:app --host 127.0.0.1.

Try POST /memory/preferences with {"text": "Use metric units."} and POST
/memory/search with {"query": "metric"} at http://127.0.0.1:8000/docs.
"""

from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, Body, Depends, FastAPI, HTTPException

from memory_remains import CurationError
from memory_remains.live import SubjectMemory


def memory_router(workspace: Path, current_user_id: Callable[[], str]) -> APIRouter:
    """Supply an authentication dependency that returns a stable, filesystem-safe account ID."""
    router = APIRouter(prefix="/memory")

    @router.post("/preferences")
    def remember(
        text: str = Body(embed=True, min_length=1, max_length=500),
        user_id: str = Depends(current_user_id),
    ):
        with SubjectMemory.open(workspace_dir=workspace, subject_id=user_id) as subject:
            try:
                write = subject.memory.curator().upsert_user_directive(text)
            except CurationError as exc:
                raise HTTPException(422, "Could not save this preference.") from exc
            # A failed index refresh leaves the Markdown write committed.
            return {"action": write.action, "indexed": write.after_write_error is None}

    @router.post("/search")
    def recall(
        query: str = Body(embed=True, min_length=1, max_length=500, pattern=r"\S"),
        user_id: str = Depends(current_user_id),
    ):
        with SubjectMemory.open(workspace_dir=workspace, subject_id=user_id) as subject:
            reply = subject.memory.search(query, corpus="memory", max_results=3)
            if reply.get("disabled") or reply.get("stale"):
                raise HTTPException(503, "Memory search is unavailable or stale.")
            return [
                {"snippet": hit["snippet"], "citation": hit["citation"]} for hit in reply["results"]
            ]

    return router


# Local demo only. Replace this fixed account with your authentication dependency.
app = FastAPI()
app.include_router(memory_router(Path("agent-memory"), lambda: "local"))

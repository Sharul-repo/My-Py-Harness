"""The chat / stream route — the heart of the back-end.

GET /api/chat/stream?session_id=...&message=...

Opens an SSE stream for one user message. The session's agent (FakeAgent now,
real Agent later) is an async generator of AgentEvents; we serialize each into
an SSE frame. The mapping is identical for both, which is the whole point of
the fake-agent phase.
"""
from fastapi import APIRouter, Request, Query, HTTPException
from fastapi.responses import StreamingResponse

from app.sse import event_to_sse, sse_frame

router = APIRouter()


@router.get("/chat/stream")
async def chat_stream(
    request: Request,
    session_id: str = Query(...),
    message: str = Query(...),
):
    store = request.app.state.store
    try:
        session = store.get(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown session_id")

    # Guard: one stream per session at a time.
    if session.state == "streaming":
        raise HTTPException(status_code=409, detail="Session is already streaming")

    session.state = "streaming"

    async def gen():
        try:
            async for event in session.agent.run(message):
                yield event_to_sse(event)
        except Exception as e:  # never let the stream die silently
            yield sse_frame(
                "AGENT_ERROR",
                {"error": str(e), "details": {"type": type(e).__name__}},
            )
        finally:
            session.state = "idle"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # disable proxy buffering
        },
    )

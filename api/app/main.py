from fastapi import (
    FastAPI,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import db
from .realtime import realtime, unread_payload
from .routers import admin, auth, messages
from .security import session_user_id

app = FastAPI(
    title="Redflux CRUD API",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(messages.router)


@app.exception_handler(HTTPException)
async def http_exception_handler(_request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(part) for part in first.get("loc", [])[1:]) or "input"
    return JSONResponse(
        status_code=422,
        content={"error": f"{field}: {first.get('msg', 'invalid input')}"},
    )


@app.get("/up")
def health():
    return {"status": "ok"}


def socket_user(websocket: WebSocket) -> dict | None:
    user_id = session_user_id(websocket.cookies.get("admin_session", ""))
    if not user_id:
        return None

    found = db.rows("SELECT id,name FROM users WHERE id=%s", [user_id])
    return found[0] if found else None


@app.websocket("/ws/notifications")
async def notifications_socket(websocket: WebSocket):
    user = socket_user(websocket)
    if not user:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    realtime.add_notification(user["id"], websocket)

    try:
        active_contact = int(websocket.query_params.get("active_contact") or 0)
    except ValueError:
        active_contact = 0

    await websocket.send_json(
        jsonable_encoder(unread_payload(user["id"], active_contact))
    )

    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        realtime.remove_notification(user["id"], websocket)


@app.websocket("/ws/messages")
async def messages_socket(websocket: WebSocket):
    user = socket_user(websocket)
    if not user:
        await websocket.close(code=1008)
        return

    try:
        contact_id = int(websocket.query_params.get("contact") or 0)
    except ValueError:
        contact_id = 0

    await websocket.accept()
    realtime.add_conversation(user["id"], contact_id, websocket)

    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        realtime.remove_conversation(user["id"], websocket)

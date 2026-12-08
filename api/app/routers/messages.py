import mimetypes
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from .. import audit, config, db
from ..deps import require_user
from ..realtime import realtime

router = APIRouter(prefix="/api")

MESSAGE_SELECT = (
    "SELECT m.id,m.sender_id,m.receiver_id,m.message,m.attachment,m.attachment_type,"
    "m.original_name,m.is_read,m.created_at,u.name AS sender_name FROM messages m "
    "JOIN users u ON u.id=m.sender_id "
)
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_MESSAGE_LENGTH = 10000


class MessageInput(BaseModel):
    message: str = ""


def upload_dir() -> Path:
    config.MESSAGE_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    return config.MESSAGE_UPLOAD_DIR


def attachment_path(name: str) -> Path:
    file_name = Path(str(name or "")).name
    if not file_name or file_name in {".", ".."}:
        raise HTTPException(status_code=404, detail="Attachment not found")
    return upload_dir() / file_name


def unread_snapshot(user_id: int, excluded_sender: int):
    count = db.rows(
        "SELECT COUNT(*) AS unread_count FROM messages "
        "WHERE receiver_id=%s AND is_read=0 AND (%s=0 OR sender_id<>%s)",
        [user_id, excluded_sender, excluded_sender],
    )
    messages = db.rows(
        "SELECT m.id AS message_id,u.id AS sender_id,u.name AS sender_name,"
        "COALESCE(NULLIF(m.message,''),CASE WHEN m.attachment_type='image' "
        "THEN 'Sent an image' ELSE 'Sent an attachment' END) AS preview,m.created_at "
        "FROM messages m JOIN users u ON u.id=m.sender_id "
        "WHERE m.receiver_id=%s AND m.is_read=0 AND (%s=0 OR m.sender_id<>%s) "
        "ORDER BY m.id DESC LIMIT 20",
        [user_id, excluded_sender, excluded_sender],
    )
    return {"count": count[0]["unread_count"], "messages": messages}


@router.get("/messages")
def inbox(
    request: Request, unread: str | None = None, exclude_sender: int = 0, user: dict = Depends(require_user)
):
    if unread is not None:
        snapshot = unread_snapshot(user["id"], exclude_sender)
        return {"unread_count": snapshot["count"], "messages": snapshot["messages"]}

    recent_users = db.rows(
        "SELECT DISTINCT u.id,u.name,u.email FROM users u JOIN messages m ON "
        "((m.sender_id=%s AND m.receiver_id=u.id) OR (m.receiver_id=%s AND m.sender_id=u.id)) "
        "ORDER BY u.name",
        [user["id"], user["id"]],
    )
    all_users = db.rows(
        "SELECT u.id,u.name,u.email,u.created_at,u.updated_at,r.name AS role "
        "FROM users u JOIN roles r ON r.id=u.role_id ORDER BY u.id DESC"
    )
    snapshot = unread_snapshot(user["id"], 0)

    return {
        "recent_users": recent_users,
        "all_users": all_users,
        "unread_count": snapshot["count"],
        "unread_messages": snapshot["messages"],
    }


@router.get("/messages/{contact_id}")
def conversation(contact_id: int, after: int | None = None, user: dict = Depends(require_user)):
    if after is not None:
        if after < 0:
            raise HTTPException(status_code=400, detail="Invalid message cursor")

        messages = db.rows(
            MESSAGE_SELECT
            + "WHERE ((m.sender_id=%s AND m.receiver_id=%s) OR (m.sender_id=%s AND m.receiver_id=%s)) "
            "AND m.id>%s ORDER BY m.id",
            [user["id"], contact_id, contact_id, user["id"], after],
        )
        if any(m["receiver_id"] == user["id"] and not m["is_read"] for m in messages):
            mark_read(user["id"], contact_id)
        return [
            {**message, "is_read": True}
            if message["receiver_id"] == user["id"]
            else message
            for message in messages
        ]

    contact = db.rows(
        "SELECT u.id,u.name,u.email,u.created_at,u.updated_at,r.name AS role "
        "FROM users u JOIN roles r ON r.id=u.role_id WHERE u.id=%s",
        [contact_id],
    )
    if not contact:
        raise HTTPException(status_code=404, detail="User not found")

    mark_read(user["id"], contact_id)
    messages = db.rows(
        MESSAGE_SELECT
        + "WHERE ((m.sender_id=%s AND m.receiver_id=%s) OR (m.sender_id=%s AND m.receiver_id=%s)) "
        "ORDER BY m.id",
        [user["id"], contact_id, contact_id, user["id"]],
    )
    return {"contact": contact[0], "messages": messages}


@router.post("/messages/{contact_id}", status_code=201)
async def send_message(
    contact_id: int, request: Request, user: dict = Depends(require_user)
):
    text = ""
    upload = None

    if request.headers.get("content-type", "").startswith("multipart/form-data"):
        form = await request.form()
        text = str(form.get("message") or "")
        candidate = form.get("attachment")
        if candidate is not None and hasattr(candidate, "read"):
            upload = candidate
    else:
        try:
            text = MessageInput(**(await request.json())).message
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(
                status_code=400, detail="Write a message or attach a file"
            )

    text = text.strip()
    attachment = None
    attachment_type = None
    original_name = None

    if upload is not None and getattr(upload, "filename", ""):
        content = await upload.read()
        if len(content) > MAX_ATTACHMENT_BYTES:
            raise HTTPException(
                status_code=400, detail="Attachment must be 10 MB or smaller"
            )
        suffix = Path(upload.filename).suffix[:16]
        attachment = f"{uuid.uuid4()}{suffix}"
        attachment_path(attachment).write_bytes(content)
        attachment_type = (
            "image" if (upload.content_type or "").startswith("image/") else "document"
        )
        original_name = Path(upload.filename).name[:255]

    if (not text and not attachment) or len(text) > MAX_MESSAGE_LENGTH:
        if attachment:
            attachment_path(attachment).unlink(missing_ok=True)
        raise HTTPException(
            status_code=400, detail="Write a message (up to 10,000 characters)"
        )

    result = db.rows(
        "INSERT INTO messages(sender_id,receiver_id,message,attachment,attachment_type,original_name) "
        "VALUES(%s,%s,%s,%s,%s,%s)",
        [user["id"], contact_id, text, attachment, attachment_type, original_name],
    )
    saved = db.rows(MESSAGE_SELECT + "WHERE m.id=%s", [result["insertId"]])

    await realtime.push_message(saved[0])
    await realtime.push_unread(contact_id)

    audit.record(
        user, "sent a direct message", "created", f"Message #{result['insertId']}"
    )
    return saved[0]


@router.delete("/messages/{message_id}", status_code=204)
def delete_message(message_id: int, user: dict = Depends(require_user)):
    message = db.rows(
        "SELECT id,sender_id,receiver_id,attachment FROM messages WHERE id=%s",
        [message_id],
    )
    if (
        not message
        or message[0]["sender_id"] != user["id"]
        and message[0]["receiver_id"] != user["id"]
    ):
        raise HTTPException(status_code=404, detail="Message not found")

    db.rows("DELETE FROM messages WHERE id=%s", [message_id])

    if message[0]["attachment"]:
        attachment_path(message[0]["attachment"]).unlink(missing_ok=True)


@router.delete("/message-conversations/{contact_id}", status_code=204)
@router.delete("/conversations/{contact_id}", status_code=204)
async def delete_conversation(contact_id: int, user: dict = Depends(require_user)):
    with db.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT attachment FROM messages WHERE "
                "(sender_id=%s AND receiver_id=%s) OR (sender_id=%s AND receiver_id=%s)",
                [user["id"], contact_id, contact_id, user["id"]],
            )
            files = cursor.fetchall()

            cursor.execute(
                "DELETE FROM messages WHERE "
                "(sender_id=%s AND receiver_id=%s) OR (sender_id=%s AND receiver_id=%s)",
                [user["id"], contact_id, contact_id, user["id"]],
            )
            cursor.execute(
                "INSERT INTO conversation_events(user_id,contact_id,event_type) "
                "VALUES(%s,%s,'conversation.deleted'),(%s,%s,'conversation.deleted')",
                [user["id"], contact_id, contact_id, user["id"]],
            )

    for file in files:
        if file["attachment"]:
            attachment_path(file["attachment"]).unlink(missing_ok=True)

    await realtime.push_conversation_deleted(user["id"], contact_id)


@router.get("/message-attachments/{message_id}")
def attachment(message_id: int, user: dict = Depends(require_user)):
    found = db.rows(
        "SELECT attachment,attachment_type,original_name,sender_id,receiver_id "
        "FROM messages WHERE id=%s",
        [message_id],
    )
    file = found[0] if found else None

    if (
        not file
        or file["sender_id"] != user["id"]
        and file["receiver_id"] != user["id"]
        or not file["attachment"]
    ):
        raise HTTPException(status_code=404, detail="Attachment not found")

    path = attachment_path(file["attachment"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Attachment not found")

    original_name = file["original_name"] or "attachment"
    content_type = (
        mimetypes.guess_type(original_name)[0] or "application/octet-stream"
        if file["attachment_type"] == "image"
        else "application/octet-stream"
    )

    return Response(
        content=path.read_bytes(),
        media_type=content_type,
        headers={
            "Content-Disposition": "inline; filename*=UTF-8''"
            + _quote(original_name),
            "Cache-Control": "private, no-store",
        },
    )


def _quote(value: str) -> str:
    from urllib.parse import quote

    return quote(value)


def mark_read(user_id: int, contact_id: int) -> None:
    db.rows(
        "UPDATE messages SET is_read=1 WHERE sender_id=%s AND receiver_id=%s AND is_read=0",
        [contact_id, user_id],
    )

from collections import defaultdict

from fastapi import WebSocket
from fastapi.encoders import jsonable_encoder


def unread_payload(user_id: int, excluded_sender: int = 0) -> dict:
    from .routers.messages import unread_snapshot

    snapshot = unread_snapshot(user_id, excluded_sender)

    return {
        "type": "unread.count",
        "unread_count": snapshot["count"],
        "messages": [
            {
                "message_id": message["message_id"],
                "sender_id": message["sender_id"],
                "sender_name": message["sender_name"],
                "preview": message["preview"],
                "created_at": message["created_at"],
            }
            for message in snapshot["messages"]
        ],
    }


class Realtime:
    """In-process fan-out for the notification and conversation sockets."""

    def __init__(self) -> None:
        self.notifications: dict[int, set[WebSocket]] = defaultdict(set)
        self.conversations: dict[int, dict[WebSocket, int]] = defaultdict(dict)

    def add_notification(self, user_id: int, socket: WebSocket) -> None:
        self.notifications[user_id].add(socket)

    def remove_notification(self, user_id: int, socket: WebSocket) -> None:
        self.notifications[user_id].discard(socket)

    def add_conversation(self, user_id: int, contact_id: int, socket: WebSocket) -> None:
        self.conversations[user_id][socket] = contact_id

    def remove_conversation(self, user_id: int, socket: WebSocket) -> None:
        self.conversations[user_id].pop(socket, None)

    async def push_unread(self, user_id: int) -> None:
        sockets = list(self.notifications.get(user_id, ()))
        if not sockets:
            return

        payload = unread_payload(user_id)
        payload["notify"] = True

        for socket in sockets:
            try:
                await socket.send_json(jsonable_encoder(payload))
            except Exception:
                self.notifications[user_id].discard(socket)

    async def push_message(self, message: dict) -> None:
        payload = {"type": "message.created", "message": message}
        participants = {message["sender_id"], message["receiver_id"]}

        for user_id in participants:
            for socket, contact_id in list(self.conversations.get(user_id, {}).items()):
                if contact_id not in participants:
                    continue
                try:
                    await socket.send_json(jsonable_encoder(payload))
                except Exception:
                    self.conversations[user_id].pop(socket, None)

    async def push_conversation_deleted(self, first_user: int, second_user: int) -> None:
        participants = {first_user, second_user}

        for user_id in participants:
            for socket, contact_id in list(self.conversations.get(user_id, {}).items()):
                if contact_id not in participants:
                    continue
                try:
                    await socket.send_json({"type": "conversation.deleted"})
                except Exception:
                    self.conversations[user_id].pop(socket, None)


realtime = Realtime()

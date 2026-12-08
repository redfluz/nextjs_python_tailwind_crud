from fastapi import HTTPException, Request

from . import db
from .security import session_user_id

USER_SELECT = (
    "SELECT u.id,u.name,u.email,u.role_id,u.created_at,u.updated_at,"
    "r.name AS role,r.is_admin AS is_admin FROM users u "
    "JOIN roles r ON r.id=u.role_id "
)


def current_user(request: Request) -> dict | None:
    user_id = session_user_id(request.cookies.get("admin_session", ""))
    if not user_id:
        return None

    found = db.rows(USER_SELECT + "WHERE u.id=%s", [user_id])
    if not found:
        return None

    user = found[0]
    user["is_admin"] = bool(user["is_admin"])
    return user


def require_user(request: Request) -> dict:
    user = current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Sign in to continue")
    return user


def require_page_access(user: dict, route_path: str, action: str) -> None:
    if user["is_admin"]:
        return

    allowed = db.rows(
        "SELECT EXISTS(SELECT 1 FROM page_permissions p JOIN pages g ON g.id=p.page_id "
        "WHERE p.role_id=%s AND g.route_path=%s AND CASE %s "
        "WHEN 'read' THEN p.can_read WHEN 'add' THEN p.can_add "
        "WHEN 'update' THEN p.can_update WHEN 'remove' THEN p.can_remove END=1) AS allowed",
        [user["role_id"], route_path, action],
    )
    if not allowed[0]["allowed"]:
        raise HTTPException(
            status_code=403,
            detail="You do not have permission to perform this action",
        )

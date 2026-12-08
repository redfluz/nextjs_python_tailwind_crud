import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from .. import db
from ..deps import require_user
from ..security import check_password, hash_password, session_seconds, sign_session

router = APIRouter(prefix="/api")


class LoginInput(BaseModel):
    email: str = ""
    password: str = ""
    remember: bool = False


class EmailInput(BaseModel):
    email: str = ""
    current_password: str = ""


class PasswordInput(BaseModel):
    password: str = ""
    password_confirmation: str = ""
    current_password: str = ""


def audit(user: dict, description: str, event: str, subject: str = "") -> None:
    db.rows(
        "INSERT INTO activity_log(description,event,actor,actor_user_id,subject) VALUES(%s,%s,%s,%s,%s)",
        [description, event, user["name"], user["id"], subject],
    )


def is_secure(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
    return forwarded == "https" or request.url.scheme == "https"


@router.post("/auth/login")
def login(input: LoginInput, request: Request, response: Response):
    found = db.rows(
        "SELECT u.id,u.name,u.email,u.password,u.role_id,u.created_at,u.updated_at,r.name AS role,r.is_admin AS is_admin "
        "FROM users u JOIN roles r ON r.id=u.role_id WHERE u.email=%s",
        [input.email.strip()],
    )
    user = found[0] if found else None

    if not user or not check_password(input.password, user["password"]):
        raise HTTPException(status_code=401, detail="Email or password is incorrect")

    user.pop("password", None)
    ttl = session_seconds(input.remember)
    expires_at = int(time.time()) + ttl
    response.set_cookie(
        "admin_session",
        sign_session(user["id"], expires_at),
        max_age=ttl,
        httponly=True,
        samesite="lax",
        secure=is_secure(request),
        path="/",
    )
    audit(user, "signed in", "login")
    return {"user": user}


@router.get("/auth/me")
def me(user: dict = Depends(require_user)):
    nav = db.rows(
        "SELECT g.name,g.route_path,g.icon,p.can_read,p.can_add,p.can_update,p.can_remove "
        "FROM page_permissions p JOIN pages g ON g.id=p.page_id "
        "WHERE p.role_id=%s AND p.can_read=1 ORDER BY g.page_order",
        [user["role_id"]],
    )
    unread = db.rows(
        "SELECT COUNT(*) AS unread_count FROM messages WHERE receiver_id=%s AND is_read=0",
        [user["id"]],
    )
    user.pop("password", None)
    return {
        "user": user,
        "role": user["role"],
        "is_admin": bool(user["is_admin"]),
        "nav": nav,
        "unread_count": unread[0]["unread_count"],
    }


@router.post("/auth/logout", status_code=204)
def logout(response: Response, user: dict = Depends(require_user)):
    audit(user, "signed out", "logout")
    response.delete_cookie("admin_session", path="/")


@router.patch("/profile/email")
def update_email(input: EmailInput, user: dict = Depends(require_user)):
    email = input.email.strip()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="Enter a valid email")

    current = db.rows("SELECT password FROM users WHERE id=%s", [user["id"]])[0]
    if not check_password(input.current_password, current["password"]):
        raise HTTPException(status_code=400, detail="Current password is incorrect")

    try:
        db.rows("UPDATE users SET email=%s WHERE id=%s", [email, user["id"]])
    except Exception:
        raise HTTPException(status_code=400, detail="Email is already in use")

    audit(user, "updated account email", "updated", f"User #{user['id']}")
    return {"saved": True}


@router.patch("/profile/password")
def update_password(input: PasswordInput, user: dict = Depends(require_user)):
    if len(input.password) < 8 or input.password != input.password_confirmation:
        raise HTTPException(
            status_code=400,
            detail="Use at least 8 characters and make both new password fields match",
        )

    current = db.rows("SELECT password FROM users WHERE id=%s", [user["id"]])[0]
    if not check_password(input.current_password, current["password"]):
        raise HTTPException(status_code=400, detail="Current password is incorrect")

    db.rows(
        "UPDATE users SET password=%s WHERE id=%s",
        [hash_password(input.password), user["id"]],
    )
    audit(user, "changed account password", "updated", f"User #{user['id']}")
    return {"saved": True}

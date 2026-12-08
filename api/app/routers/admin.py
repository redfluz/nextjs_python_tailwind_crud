import json
from io import BytesIO

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .. import audit, db
from ..deps import require_page_access, require_user
from ..security import hash_password

router = APIRouter(prefix="/api")

ACTION_FLAGS = ("can_read", "can_add", "can_update", "can_remove")


class UserInput(BaseModel):
    name: str = ""
    email: str = ""
    password: str | None = None
    role: str | None = None


class RoleInput(BaseModel):
    name: str = ""
    is_admin: bool | None = None


class PageInput(BaseModel):
    name: str = ""
    route_path: str = ""
    icon: str | None = None
    order: int | None = None


class ActionsInput(BaseModel):
    can_read: bool = False
    can_add: bool = False
    can_update: bool = False
    can_remove: bool = False


class PermissionsInput(BaseModel):
    role_id: int
    pages: dict[str, ActionsInput] = {}


def role_exists(role_id: int) -> dict:
    found = db.rows("SELECT id,name,is_admin FROM roles WHERE id=%s", [role_id])
    if not found:
        raise HTTPException(status_code=404, detail="Role not found")
    return found[0]


# --- Users ---------------------------------------------------------------


@router.get("/users")
def list_users(user: dict = Depends(require_user)):
    require_page_access(user, "/users", "read")
    return db.rows(
        "SELECT u.id,u.name,u.email,u.created_at,u.updated_at,r.name AS role "
        "FROM users u JOIN roles r ON r.id=u.role_id ORDER BY u.id DESC"
    )


@router.get("/users/export/pdf")
def export_users_pdf(user: dict = Depends(require_user)):
    require_page_access(user, "/users", "read")

    users = db.rows(
        "SELECT u.id,u.name,u.email,u.created_at,r.name AS role "
        "FROM users u JOIN roles r ON r.id=u.role_id ORDER BY u.name"
    )

    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, title="Users", author="Redflux")
    styles = getSampleStyleSheet()

    data = [["ID", "Name", "Email", "Role", "Created"]]
    for row in users:
        data.append(
            [
                str(row["id"]),
                row["name"],
                row["email"],
                row["role"],
                str(row["created_at"])[:19],
            ]
        )

    table = Table(data, repeatRows=1, colWidths=[40, 110, 170, 80, 100])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dc2626")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#e5e7eb")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f9fafb")]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )

    document.build([Paragraph("Users", styles["Title"]), Spacer(1, 12), table])
    audit.record(user, "exported users as PDF", "exported", "Users")

    return Response(
        content=buffer.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="users.pdf"'},
    )


@router.post("/users")
def create_user(input: UserInput, user: dict = Depends(require_user)):
    require_page_access(user, "/users", "add")
    return save_user(input, 0, user)


@router.put("/users/{user_id}")
def update_user(user_id: int, input: UserInput, user: dict = Depends(require_user)):
    require_page_access(user, "/users", "update")
    return save_user(input, user_id, user)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, user: dict = Depends(require_user)):
    require_page_access(user, "/users", "remove")

    if user_id == user["id"]:
        raise HTTPException(
            status_code=400,
            detail="You cannot delete the account you are signed in with",
        )

    target = db.rows("SELECT id,name FROM users WHERE id=%s", [user_id])
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    db.rows("DELETE FROM users WHERE id=%s", [user_id])
    audit.record(user, f"deleted user {target[0]['name']}", "deleted", f"User #{user_id}")


def save_user(input: UserInput, user_id: int, actor: dict) -> dict:
    name = input.name.strip()
    email = input.email.strip()
    role_name = (input.role or "viewer").strip()
    password = input.password or ""

    if not name or not email:
        raise HTTPException(status_code=400, detail="Name and email are required")
    if not user_id and len(password) < 8:
        raise HTTPException(
            status_code=400, detail="Password must contain at least 8 characters"
        )

    role = db.rows("SELECT id FROM roles WHERE name=%s", [role_name])
    if not role:
        raise HTTPException(status_code=400, detail="Selected role does not exist")

    created = user_id == 0
    hashed = hash_password(password) if password else ""

    try:
        if created:
            result = db.rows(
                "INSERT INTO users(name,email,password,role_id) VALUES(%s,%s,%s,%s)",
                [name, email, hashed, role[0]["id"]],
            )
            user_id = result["insertId"]
        elif hashed:
            db.rows(
                "UPDATE users SET name=%s,email=%s,password=%s,role_id=%s WHERE id=%s",
                [name, email, hashed, role[0]["id"], user_id],
            )
        else:
            db.rows(
                "UPDATE users SET name=%s,email=%s,role_id=%s WHERE id=%s",
                [name, email, role[0]["id"], user_id],
            )
    except Exception:
        raise HTTPException(
            status_code=400,
            detail="Could not save user; check that the email is unique and the selected role exists",
        )

    event = "created" if created else "updated"
    audit.record(actor, f"{event} user {name}", event, f"User #{user_id}")

    saved = db.rows(
        "SELECT u.id,u.name,u.email,u.created_at,u.updated_at,r.name AS role "
        "FROM users u JOIN roles r ON r.id=u.role_id WHERE u.id=%s",
        [user_id],
    )
    return saved[0]


# --- Roles ---------------------------------------------------------------


@router.get("/roles")
def list_roles(user: dict = Depends(require_user)):
    require_page_access(user, "/roles", "read")
    return db.rows("SELECT id,name,is_admin FROM roles ORDER BY id")


@router.post("/roles")
def create_role(input: RoleInput, user: dict = Depends(require_user)):
    require_page_access(user, "/roles", "add")
    return save_role(input, 0, user)


@router.put("/roles/{role_id}")
def update_role(role_id: int, input: RoleInput, user: dict = Depends(require_user)):
    require_page_access(user, "/roles", "update")
    return save_role(input, role_id, user)


@router.delete("/roles/{role_id}", status_code=204)
def delete_role(role_id: int, user: dict = Depends(require_user)):
    require_page_access(user, "/roles", "remove")

    role = role_exists(role_id)
    if role["is_admin"]:
        raise HTTPException(status_code=400, detail="You cannot delete an administrator role")

    assigned = db.rows(
        "SELECT EXISTS(SELECT 1 FROM users WHERE role_id=%s) AS assigned", [role_id]
    )
    if assigned[0]["assigned"]:
        raise HTTPException(
            status_code=400, detail="You cannot delete a role that is assigned to users"
        )

    db.rows("DELETE FROM roles WHERE id=%s", [role_id])
    audit.record(user, "deleted a role", "deleted", f"Role #{role_id}")


def save_role(input: RoleInput, role_id: int, actor: dict) -> dict:
    name = input.name.strip()
    if not name or len(name) > 40:
        raise HTTPException(status_code=400, detail="Role name must be 1–40 characters")

    existing = role_exists(role_id) if role_id else None
    wants_admin = (
        existing["is_admin"]
        if input.is_admin is None and existing
        else bool(input.is_admin)
    )

    if not actor["is_admin"] and (wants_admin or (existing and existing["is_admin"])):
        raise HTTPException(
            status_code=403, detail="Only administrators can manage administrator roles"
        )

    if existing and existing["is_admin"] and not wants_admin:
        others = db.rows(
            "SELECT EXISTS(SELECT 1 FROM roles r JOIN users u ON u.role_id=r.id "
            "WHERE r.is_admin=1 AND r.id<>%s) AS another",
            [role_id],
        )
        if not others[0]["another"]:
            raise HTTPException(
                status_code=400, detail="You cannot remove the last administrator role"
            )

    try:
        if existing:
            db.rows(
                "UPDATE roles SET name=%s,is_admin=%s WHERE id=%s",
                [name, wants_admin, role_id],
            )
        else:
            result = db.rows(
                "INSERT INTO roles(name,is_admin) VALUES(%s,%s)", [name, wants_admin]
            )
            role_id = result["insertId"]
            db.rows(
                "INSERT IGNORE INTO page_permissions(role_id,page_id,can_read,can_add,can_update,can_remove) "
                "SELECT %s,id,0,0,0,0 FROM pages",
                [role_id],
            )
    except Exception:
        raise HTTPException(
            status_code=400, detail="Could not save role; names must be unique"
        )

    event = "updated" if existing else "created"
    audit.record(actor, f"{event} role {name}", event, f"Role #{role_id}")

    return {"id": role_id, "name": name, "is_admin": wants_admin}


# --- Pages ---------------------------------------------------------------


@router.get("/pages")
def list_pages(user: dict = Depends(require_user)):
    require_page_access(user, "/pages", "read")
    return db.rows(
        "SELECT id,name,route_path,icon,page_order AS `order` FROM pages ORDER BY page_order"
    )


@router.get("/pages/access")
def page_access(route: str = "", user: dict = Depends(require_user)):
    route_path = route.strip()
    if not route_path:
        raise HTTPException(status_code=400, detail="Provide a route")

    if user["is_admin"]:
        return {
            "route_path": route_path,
            "can_read": True,
            "can_add": True,
            "can_update": True,
            "can_remove": True,
        }

    access = db.rows(
        "SELECT g.route_path,p.can_read,p.can_add,p.can_update,p.can_remove "
        "FROM page_permissions p JOIN pages g ON g.id=p.page_id "
        "WHERE p.role_id=%s AND g.route_path=%s",
        [user["role_id"], route_path],
    )
    if not access or not access[0]["can_read"]:
        raise HTTPException(status_code=403, detail="Your role cannot read this page")
    return access[0]


@router.post("/pages")
def create_page(input: PageInput, user: dict = Depends(require_user)):
    require_page_access(user, "/pages", "add")
    return save_page(input, 0, user)


@router.put("/pages/{page_id}")
def update_page(page_id: int, input: PageInput, user: dict = Depends(require_user)):
    require_page_access(user, "/pages", "update")
    return save_page(input, page_id, user)


@router.delete("/pages/{page_id}", status_code=204)
def delete_page(page_id: int, user: dict = Depends(require_user)):
    require_page_access(user, "/pages", "remove")
    db.rows("DELETE FROM pages WHERE id=%s", [page_id])
    audit.record(user, "deleted a page", "deleted", f"Page #{page_id}")


def save_page(input: PageInput, page_id: int, actor: dict) -> dict:
    name = input.name.strip()
    route_path = input.route_path
    if not name or not route_path.startswith("/"):
        raise HTTPException(
            status_code=400, detail="Provide a name and an app path starting with /"
        )

    icon = input.icon or "layout-list"
    order = input.order or 0
    created = page_id == 0

    try:
        if created:
            result = db.rows(
                "INSERT INTO pages(name,route_path,icon,page_order) VALUES(%s,%s,%s,%s)",
                [name, route_path, icon, order],
            )
            page_id = result["insertId"]
            db.rows(
                "INSERT IGNORE INTO page_permissions(role_id,page_id,can_read,can_add,can_update,can_remove) "
                "SELECT id,%s,0,0,0,0 FROM roles",
                [page_id],
            )
        else:
            db.rows(
                "UPDATE pages SET name=%s,route_path=%s,icon=%s,page_order=%s WHERE id=%s",
                [name, route_path, icon, order, page_id],
            )
    except Exception:
        raise HTTPException(
            status_code=400, detail="Could not save page; the path may already be in use"
        )

    event = "created" if created else "updated"
    audit.record(actor, f"{event} page {name}", event, f"Page #{page_id}")

    return {"id": page_id, "name": name, "route_path": route_path, "icon": icon, "order": order}


# --- Page permissions ----------------------------------------------------


@router.get("/page-permissions")
def permission_grid(user: dict = Depends(require_user)):
    require_page_access(user, "/page-permissions", "read")

    roles = db.rows("SELECT id,name FROM roles ORDER BY name")
    pages = db.rows("SELECT id,name FROM pages ORDER BY page_order")
    permissions = db.rows(
        "SELECT role_id,page_id,can_read,can_add,can_update,can_remove FROM page_permissions"
    )

    grid = []
    for role in roles:
        page_rows = []
        for page in pages:
            permission = next(
                (
                    row
                    for row in permissions
                    if row["role_id"] == role["id"] and row["page_id"] == page["id"]
                ),
                None,
            )
            page_rows.append(
                {
                    "page_id": page["id"],
                    "page_name": page["name"],
                    "can_read": bool(permission and permission["can_read"]),
                    "can_add": bool(permission and permission["can_add"]),
                    "can_update": bool(permission and permission["can_update"]),
                    "can_remove": bool(permission and permission["can_remove"]),
                }
            )
        grid.append(
            {"role_id": role["id"], "role_name": role["name"], "pages": page_rows}
        )

    return {"grid": grid}


@router.put("/page-permissions")
def save_permissions(input: PermissionsInput, user: dict = Depends(require_user)):
    require_page_access(user, "/page-permissions", "update")

    target = role_exists(input.role_id)
    actor_role = (
        db.rows("SELECT id,name,is_admin FROM roles WHERE id=%s", [user["role_id"]])[0]
        if user["role_id"]
        else None
    )
    actor_is_admin = bool(actor_role and actor_role["is_admin"])

    if target["is_admin"] and not actor_is_admin:
        raise HTTPException(
            status_code=403, detail="Only administrators can change an administrator role"
        )

    if not actor_is_admin:
        own_rows = db.rows(
            "SELECT page_id,can_read,can_add,can_update,can_remove FROM page_permissions WHERE role_id=%s",
            [user["role_id"]],
        )
        existing_rows = db.rows(
            "SELECT page_id,can_read,can_add,can_update,can_remove FROM page_permissions WHERE role_id=%s",
            [input.role_id],
        )
        own_by_page = {row["page_id"]: row for row in own_rows}
        existing_by_page = {row["page_id"]: row for row in existing_rows}

        for page_id, actions in input.pages.items():
            own = own_by_page.get(int(page_id), {})
            existing = existing_by_page.get(int(page_id), {})
            for flag in ACTION_FLAGS:
                enabling = getattr(actions, flag) and not existing.get(flag, False)
                if enabling and not own.get(flag, False):
                    raise HTTPException(
                        status_code=403,
                        detail="You cannot grant permissions you do not have",
                    )

    with db.transaction() as connection:
        with connection.cursor() as cursor:
            for page_id, actions in input.pages.items():
                cursor.execute(
                    "INSERT INTO page_permissions(role_id,page_id,can_read,can_add,can_update,can_remove) "
                    "VALUES(%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE "
                    "can_read=VALUES(can_read),can_add=VALUES(can_add),"
                    "can_update=VALUES(can_update),can_remove=VALUES(can_remove)",
                    [
                        input.role_id,
                        int(page_id),
                        actions.can_read,
                        actions.can_add,
                        actions.can_update,
                        actions.can_remove,
                    ],
                )

    audit.record(
        user, "updated role page permissions", "permissions", f"Role #{input.role_id}"
    )
    return {"saved": True}


# --- Activity ------------------------------------------------------------


@router.get("/activity")
def activity(user: dict = Depends(require_user)):
    require_page_access(user, "/activity", "read")

    columns = (
        "id,description,event,actor,actor_user_id,subject,changes_json,created_at"
    )
    if user["is_admin"]:
        rows = db.rows(f"SELECT {columns} FROM activity_log ORDER BY id DESC LIMIT 100")
    else:
        rows = db.rows(
            f"SELECT {columns} FROM activity_log WHERE actor_user_id=%s ORDER BY id DESC LIMIT 100",
            [user["id"]],
        )

    for row in rows:
        changes = row.pop("changes_json", None)
        row["attribute_changes"] = json.loads(changes) if changes else None

    return {"activities": rows}

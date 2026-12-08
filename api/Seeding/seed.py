import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.security import hash_password  # noqa: E402

ROLES = [("admin", True), ("manager", False), ("viewer", False)]

PAGES = [
    ("Users", "/users", "layout-list", 10),
    ("Roles", "/roles", "shield-check", 20),
    ("Pages", "/pages", "book-open", 30),
    ("Page Permissions", "/page-permissions", "sliders-horizontal", 40),
    ("Activity", "/activity", "activity", 50),
]

ACCOUNTS = [
    ("Site Administrator", "admin@example.com", "admin"),
    ("Content Manager", "manager@example.com", "manager"),
    ("Read Only", "viewer@example.com", "viewer"),
]


def main() -> None:
    for name, is_admin in ROLES:
        db.rows(
            "INSERT INTO roles(name,is_admin) VALUES(%s,%s) "
            "ON DUPLICATE KEY UPDATE is_admin=VALUES(is_admin)",
            [name, is_admin],
        )

    for name, route_path, icon, order in PAGES:
        db.rows(
            "INSERT INTO pages(name,route_path,icon,page_order) VALUES(%s,%s,%s,%s) "
            "ON DUPLICATE KEY UPDATE name=VALUES(name),icon=VALUES(icon),page_order=VALUES(page_order)",
            [name, route_path, icon, order],
        )

    roles = {role["name"]: role["id"] for role in db.rows("SELECT id,name FROM roles")}
    pages = db.rows("SELECT id FROM pages")

    for role_name, role_id in roles.items():
        for page in pages:
            if role_name == "admin":
                flags = (1, 1, 1, 1)
            elif role_name == "manager":
                flags = (1, 1, 1, 0)
            else:
                flags = (1, 0, 0, 0)

            db.rows(
                "INSERT IGNORE INTO page_permissions(role_id,page_id,can_read,can_add,can_update,can_remove) "
                "VALUES(%s,%s,%s,%s,%s,%s)",
                [role_id, page["id"], *flags],
            )

    password = hash_password("password")
    for name, email, role_name in ACCOUNTS:
        db.rows(
            "INSERT IGNORE INTO users(name,email,password,role_id) VALUES(%s,%s,%s,%s)",
            [name, email, password, roles[role_name]],
        )

    if not db.rows("SELECT id FROM messages LIMIT 1"):
        db.rows(
            "INSERT INTO messages(sender_id,receiver_id,message) VALUES(%s,%s,%s),(%s,%s,%s)",
            [
                roles and db.rows("SELECT id FROM users WHERE email=%s", ["admin@example.com"])[0]["id"],
                db.rows("SELECT id FROM users WHERE email=%s", ["manager@example.com"])[0]["id"],
                "Welcome to the FastAPI port!",
                db.rows("SELECT id FROM users WHERE email=%s", ["manager@example.com"])[0]["id"],
                db.rows("SELECT id FROM users WHERE email=%s", ["admin@example.com"])[0]["id"],
                "Thanks, good to be here.",
            ],
        )

    print("demo roles, pages, permissions and accounts are ready")


if __name__ == "__main__":
    main()

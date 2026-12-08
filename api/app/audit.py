from . import db


def record(actor: dict, description: str, event: str, subject: str = "") -> None:
    db.rows(
        "INSERT INTO activity_log(description,event,actor,actor_user_id,subject) VALUES(%s,%s,%s,%s,%s)",
        [description, event, actor["name"], actor["id"], subject],
    )

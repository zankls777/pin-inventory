"""模块A：人员 / 组别 / 系统用户管理。"""
from werkzeug.security import generate_password_hash

from db import now, all_rows, one_row, scalar, transaction
import config


def list_personnel(conn, role_type="", team_group="", active_only=True, page=1, size=200):
    where = ["1=1"]
    args = []
    if active_only:
        where.append("active = 1")
    if role_type:
        where.append("role_type = ?")
        args.append(role_type)
    if team_group:
        where.append("team_group = ?")
        args.append(team_group)
    clause = " AND ".join(where)
    total = scalar(conn, "SELECT COUNT(*) FROM personnel WHERE " + clause, args)
    items = all_rows(conn, "SELECT * FROM personnel WHERE " + clause +
                     " ORDER BY role_type, team_group, name LIMIT ? OFFSET ?",
                     args + [size, (page - 1) * size])
    return {"total": total, "page": page, "size": size, "items": items}


def create_personnel(conn, data):
    name = str(data.get("name", "")).strip()
    role_type = str(data.get("role_type", "")).strip().upper()
    if not name or role_type not in config.PERSONNEL_ROLES:
        raise ValueError("name 必填，role_type 必须是 TECH/QC/GROUP")
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO personnel(name,role_type,team_group,active,created_at) VALUES(?,?,?,?,?)",
            (name, role_type, data.get("team_group", ""), int(data.get("active", 1)), now()),
        )
    return one_row(conn, "SELECT * FROM personnel WHERE person_id = ?", (cur.lastrowid,))


def ensure_group(conn, name, operator=""):
    """组别只有一个数据源：personnel 表里 role_type='GROUP' 的人员记录。

    工单/封条里手录了新组别时，除了写入单据，同时补一条组别档案，
    这样「人员与组别」页与工单「组别」下拉永远是同一份数据。
    同名（忽略大小写）已存在就跳过，不重复建档。
    """
    name = str(name or "").strip()
    if not name:
        return {"created": False, "name": ""}
    exists = one_row(conn, "SELECT person_id FROM personnel WHERE role_type = 'GROUP' "
                           "AND lower(name) = lower(?)", (name,))
    if exists:
        return {"created": False, "name": name, "person_id": exists["person_id"]}
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO personnel(name,role_type,team_group,active,created_at) VALUES(?,?,?,?,?)",
            (name, "GROUP", "", 1, now()),
        )
    return {"created": True, "name": name, "person_id": cur.lastrowid}


def update_personnel(conn, person_id, data):
    allowed = {k: data[k] for k in ("name", "role_type", "team_group", "active") if k in data}
    if "role_type" in allowed and allowed["role_type"].upper() not in config.PERSONNEL_ROLES:
        raise ValueError("role_type 必须是 TECH/QC/GROUP")
    if not allowed:
        return one_row(conn, "SELECT * FROM personnel WHERE person_id = ?", (person_id,))
    if "role_type" in allowed:
        allowed["role_type"] = allowed["role_type"].upper()
    sets = ", ".join(f"{k} = ?" for k in allowed)
    with transaction(conn):
        conn.execute(f"UPDATE personnel SET {sets} WHERE person_id = ?",
                     list(allowed.values()) + [person_id])
    return one_row(conn, "SELECT * FROM personnel WHERE person_id = ?", (person_id,))


def delete_personnel(conn, person_id, hard=False):
    """默认停用（保留历史单据里的姓名文本）；hard=True 时物理删除。"""
    if hard:
        with transaction(conn):
            conn.execute("DELETE FROM personnel WHERE person_id = ?", (person_id,))
        return {"person_id": person_id, "deleted": True}
    with transaction(conn):
        conn.execute("UPDATE personnel SET active = 0 WHERE person_id = ?", (person_id,))
    return {"person_id": person_id, "disabled": True}


def list_users(conn, page=1, size=200):
    total = scalar(conn, "SELECT COUNT(*) FROM system_user")
    items = all_rows(conn, """SELECT user_id,username,name,role,team_group,email,phone,active,created_at
                              FROM system_user ORDER BY user_id LIMIT ? OFFSET ?""",
                     (size, (page - 1) * size))
    return {"total": total, "page": page, "size": size, "items": items}


def create_user(conn, data):
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    role = str(data.get("role", "technician")).lower()
    if not username or not password:
        raise ValueError("username / password 必填")
    if role not in config.ROLES:
        raise ValueError("role 必须是 admin/technician/qc")
    with transaction(conn):
        cur = conn.execute(
            """INSERT INTO system_user(username,password_hash,name,role,team_group,email,phone,active,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (username, generate_password_hash(password), data.get("name", username), role,
             data.get("team_group", ""), data.get("email", ""), data.get("phone", ""),
             int(data.get("active", 1)), now()),
        )
    return one_row(conn, "SELECT user_id,username,name,role,team_group,email,phone,active FROM system_user WHERE user_id = ?",
                   (cur.lastrowid,))


def update_user(conn, user_id, data):
    allowed = {k: data[k] for k in ("name", "role", "team_group", "email", "phone", "active") if k in data}
    if "role" in allowed and allowed["role"].lower() not in config.ROLES:
        raise ValueError("role 必须是 admin/technician/qc")
    if "role" in allowed:
        allowed["role"] = allowed["role"].lower()
    if data.get("password"):
        allowed["password_hash"] = generate_password_hash(str(data["password"]))
    if not allowed:
        return one_row(conn, "SELECT user_id,username,name,role FROM system_user WHERE user_id = ?", (user_id,))
    sets = ", ".join(f"{k} = ?" for k in allowed)
    with transaction(conn):
        conn.execute(f"UPDATE system_user SET {sets} WHERE user_id = ?", list(allowed.values()) + [user_id])
    return one_row(conn, "SELECT user_id,username,name,role,team_group,email,phone,active FROM system_user WHERE user_id = ?",
                   (user_id,))


def delete_user(conn, user_id, requester_id=None):
    """物理删除账号。

    两条硬约束（否则会把系统锁死）：
    1) 不能删自己；
    2) 不能删掉最后一个启用状态的管理员。
    """
    row = one_row(conn, "SELECT user_id,username,role,active FROM system_user WHERE user_id = ?", (user_id,))
    if not row:
        raise ValueError("账号不存在")
    if requester_id is not None and int(requester_id) == int(user_id):
        raise ValueError("不能删除当前登录的账号")
    if row["role"] == "admin" and row["active"]:
        admins = scalar(conn, "SELECT COUNT(*) FROM system_user WHERE role = 'admin' AND active = 1")
        if admins <= 1:
            raise ValueError("至少保留一个启用的管理员账号")
    with transaction(conn):
        conn.execute("DELETE FROM system_user WHERE user_id = ?", (user_id,))
    return {"user_id": user_id, "username": row["username"], "deleted": True}


def authenticate(conn, username, password):
    from werkzeug.security import check_password_hash
    row = one_row(conn, "SELECT * FROM system_user WHERE username = ? AND active = 1", (username,))
    if row and check_password_hash(row["password_hash"], password):
        return {k: row[k] for k in ("user_id", "username", "name", "role", "team_group", "email")}
    return None

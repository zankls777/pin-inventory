"""模块G：操作日志——记录与查询所有写操作。"""
import config
from db import now, all_rows, scalar, transaction, today


def write_log(conn, operator="", operator_id=None, method="", module="", path="",
             target="", detail="", status_code=0, ip=""):
    """纯写入，供 after_request 钩子在同一请求连接内调用。detail 截断防日志膨胀。"""
    conn.execute(
        """INSERT INTO operation_log(operator,operator_id,method,module,path,target,detail,status_code,ip,created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (operator, operator_id, method, module, path[:200], target[:120],
         str(detail)[:500], int(status_code or 0), ip[:64], now()),
    )


def list_logs(conn, filters=None, page=1, size=50):
    """多条件查询：操作人 / 模块 / 方法 / 日期段 / 关键字（路径、对象、明细）。"""
    f = filters or {}
    where = ["1=1"]
    args = []
    if f.get("operator"):
        where.append("operator LIKE ?")
        args.append("%" + f["operator"] + "%")
    for key in ("module", "method"):
        if f.get(key):
            where.append(f"{key} = ?")
            args.append(f[key])
    if f.get("date_from"):
        where.append("substr(created_at,1,10) >= ?")
        args.append(f["date_from"])
    if f.get("date_to"):
        where.append("substr(created_at,1,10) <= ?")
        args.append(f["date_to"])
    if f.get("keyword"):
        where.append("(path LIKE ? OR target LIKE ? OR detail LIKE ?)")
        args += ["%" + f["keyword"] + "%"] * 3
    if f.get("status_code"):
        where.append("status_code = ?")
        args.append(int(f["status_code"]))
    clause = " AND ".join(where)
    total = scalar(conn, "SELECT COUNT(*) FROM operation_log WHERE " + clause, args)
    items = all_rows(conn, "SELECT * FROM operation_log WHERE " + clause +
                     " ORDER BY log_id DESC LIMIT ? OFFSET ?", args + [size, (page - 1) * size])
    return {"total": total, "page": page, "size": size, "items": items}


def clear_logs(conn, before="", operator=""):
    """清理日志：before 给日期时清该日（含）之前，否则全清；operator 只清指定人的记录。
    复杂度 O(N) 全表删，日志量大时建议按月分段清理。"""
    where = ["1=1"]
    args = []
    if before:
        where.append("substr(created_at,1,10) <= ?")
        args.append(before)
    if operator:
        where.append("operator = ?")
        args.append(operator)
    with transaction(conn):
        cur = conn.execute("DELETE FROM operation_log WHERE " + " AND ".join(where), args)
    return {"deleted": cur.rowcount, "before": before or "全部", "date": today()}

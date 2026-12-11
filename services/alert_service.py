"""模块B：低库存预警、通知分发、采购申请建议。"""
import json
import math
import smtplib
from email.message import EmailMessage

import config
from db import now, today, all_rows, one_row, scalar
from services.labels import label


def dispatch(subject, message, recipients=None):
    """通知通道：SMTP 启用时发真实邮件；否则/失败时落地 outbox.jsonl 作为消息通道。"""
    targets = [x for x in (recipients or config.MAIL_TO) if x]
    channel = "OUTBOX"
    status = "SENT"
    error = ""
    if config.MAIL_ENABLED and targets:
        try:
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = config.MAIL_FROM
            msg["To"] = ", ".join(targets)
            msg.set_content(message)
            if config.MAIL_USE_SSL:
                client = smtplib.SMTP_SSL(config.MAIL_HOST, config.MAIL_PORT, timeout=config.MAIL_TIMEOUT)
            else:
                client = smtplib.SMTP(config.MAIL_HOST, config.MAIL_PORT, timeout=config.MAIL_TIMEOUT)
            with client:
                if config.MAIL_USE_TLS:
                    client.starttls()
                if config.MAIL_USER:
                    client.login(config.MAIL_USER, config.MAIL_PASSWORD)
                client.send_message(msg)
            channel = "SMTP"
        except Exception as exc:  # 邮件服务不可用时降级为消息通道，不丢预警
            channel = "OUTBOX"
            status = "FALLBACK"
            error = str(exc)
    config.ensure_dirs()
    entry = {"ts": now(), "subject": subject, "message": message,
             "recipients": targets, "channel": channel, "status": status, "error": error}
    with open(config.OUTBOX_PATH, "a", encoding="utf-8") as fp:
        fp.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return {"channel": channel, "status": status, "recipients": targets, "error": error}


def evaluate(conn, pin_no, operator=""):
    """库存变动后调用：同 pin 同日同级别只发一次，避免连续出库刷屏。"""
    row = one_row(conn, """SELECT b.safety_stock, COALESCE(i.current_qty,0) AS current_qty, b.is_deleted
                           FROM pin_base_info b LEFT JOIN pin_inventory i ON i.pin_no = b.pin_no
                           WHERE b.pin_no = ?""", (pin_no,))
    if not row or row["is_deleted"]:
        return {"level": "OK", "notified": False}
    safety, current = row["safety_stock"], row["current_qty"]
    result = {"pin_no": pin_no, "current_qty": current, "safety_stock": safety,
              "level": "OK", "notified": False, "purchase_request_id": None}
    if current >= safety:
        last = one_row(conn, """SELECT level FROM alert_log WHERE pin_no = ?
                                ORDER BY alert_id DESC LIMIT 1""", (pin_no,))
        if last and last["level"] in ("LOW", "CRITICAL"):
            conn.execute("""INSERT INTO alert_log(pin_no,current_qty,safety_stock,level,channel,target,status,message,created_at)
                            VALUES(?,?,?,'RECOVERED','LOG','','SENT',?,?)""",
                         (pin_no, current, safety, f"{pin_no} 库存恢复：{current} / 安全 {safety}", now()))
            conn.execute("""UPDATE purchase_request SET status = 'CLOSED'
                            WHERE pin_no = ? AND source = 'ALERT' AND status = 'OPEN'""", (pin_no,))
            result["level"] = "RECOVERED"
        return result

    level = "CRITICAL" if current <= 0 else "LOW"
    result["level"] = level
    dup = scalar(conn, """SELECT COUNT(*) FROM alert_log
                          WHERE pin_no = ? AND level = ? AND substr(created_at,1,10) = ?""",
                 (pin_no, level, today()))
    subject = f"[PIN库存预警] {pin_no} {label(level)}"
    body = (f"PIN型号: {pin_no}\n现在库: {current}\n安全在库: {safety}\n"
            f"预警级别: {label(level)}\n缺口: {safety - current}\n时间: {now()}\n操作人: {operator}\n"
            f"建议采购量: {suggest_qty(safety, current)}\n请及时处理。")
    notice = {"channel": "LOG", "status": "SENT", "recipients": []}
    if not dup:
        notice = dispatch(subject, body)
    conn.execute("""INSERT INTO alert_log(pin_no,current_qty,safety_stock,level,channel,target,status,message,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                 (pin_no, current, safety, level, notice["channel"],
                  ",".join(notice["recipients"]), notice["status"],
                  body if not dup else f"(合并通知) {body.splitlines()[0]}", now()))
    result["notified"] = not dup

    open_req = one_row(conn, """SELECT request_id,qty FROM purchase_request
                                WHERE pin_no = ? AND source = 'ALERT' AND status = 'OPEN'
                                  AND request_date = ?""", (pin_no, today()))
    if not open_req:
        qty = suggest_qty(safety, current)
        cur = conn.execute("""INSERT INTO purchase_request(pin_no,request_date,qty,source,status,operator,note,created_at)
                              VALUES(?,?,?,'ALERT','OPEN',?,?,?)""",
                           (pin_no, today(), qty, operator, f"{label(level)} 预警自动生成", now()))
        result["purchase_request_id"] = cur.lastrowid
    else:
        result["purchase_request_id"] = open_req["request_id"]
    return result


def suggest_qty(safety, current):
    return max(config.SUGGEST_MIN_QTY, math.ceil(max(0, safety - current) * config.SUGGEST_MULTIPLIER))


def low_stock_rows(conn):
    return all_rows(conn, """SELECT b.pin_no, b.spec, b.supplier, b.safety_stock,
                                    COALESCE(i.current_qty,0) AS current_qty,
                                    COALESCE(i.current_qty,0) - b.safety_stock AS gap
                             FROM pin_base_info b LEFT JOIN pin_inventory i ON i.pin_no = b.pin_no
                             WHERE b.is_deleted = 0 AND COALESCE(i.current_qty,0) < b.safety_stock
                             ORDER BY gap ASC, b.pin_no""")


def purchase_suggestions(conn):
    rows = low_stock_rows(conn)
    for r in rows:
        r["suggest_qty"] = suggest_qty(r["safety_stock"], r["current_qty"])
    return {"items": rows, "total": len(rows)}


def list_alerts(conn, pin_no="", limit=100):
    where = ["1=1"]
    args = []
    if pin_no:
        where.append("pin_no = ?")
        args.append(pin_no)
    return all_rows(conn, "SELECT * FROM alert_log WHERE " + " AND ".join(where) +
                    " ORDER BY alert_id DESC LIMIT ?", args + [limit])


def dispatch_pending(conn):
    """手动触发：把当前所有低库存项重新汇总成一条通知。"""
    rows = purchase_suggestions(conn)["items"]
    if not rows:
        return {"sent": False, "count": 0, "reason": "无低库存项"}
    lines = ["PIN NO,现在库,安全在库,建议采购量"]
    lines += [f"{r['pin_no']},{r['current_qty']},{r['safety_stock']},{r['suggest_qty']}" for r in rows]
    notice = dispatch("[PIN库存预警] 低库存汇总", "\n".join(lines))
    return {"sent": True, "count": len(rows), **notice}

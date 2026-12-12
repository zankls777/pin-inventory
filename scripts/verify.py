"""端到端验证：python scripts/verify.py
使用独立的 data/verify/verify.sqlite3，不改动业务库。全部接口 + 联动 + 导出 + 上传真实执行。"""
import io
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V_DIR = ROOT / "data" / "verify"
V_DIR.mkdir(parents=True, exist_ok=True)
os.environ["PIN_DATA_DIR"] = str(V_DIR)
os.environ["PIN_DB_PATH"] = str(V_DIR / "verify.sqlite3")
os.environ["PIN_UPLOAD_DIR"] = str(V_DIR / "uploads")
os.environ["PIN_EXPORT_DIR"] = str(V_DIR / "exports")
os.environ["PIN_OUTBOX"] = str(V_DIR / "outbox.jsonl")
for suffix in ("", "-wal", "-shm"):
    Path(str(V_DIR / "verify.sqlite3") + suffix).unlink(missing_ok=True)
sys.path.insert(0, str(ROOT))

from openpyxl import Workbook, load_workbook  # noqa: E402
from app import app  # noqa: E402

client = app.test_client()
FAILED = []
TOTAL = [0]


def check(name, fn):
    TOTAL[0] += 1
    try:
        detail = fn()
        print(f"[PASS] {name}" + (f" | {detail}" if detail else ""))
    except Exception as exc:
        FAILED.append(name)
        print(f"[FAIL] {name} | {type(exc).__name__}: {exc}")


def expect(resp, code=200):
    assert resp.status_code == code, f"HTTP {resp.status_code}: {resp.get_data(as_text=True)[:300]}"
    return resp.get_json()


def jget(url):
    return expect(client.get(url))


def jpost(url, data):
    return expect(client.post(url, json=data))


def board_row(pin_no):
    data = jget("/api/inventory/board?size=1000")
    return next(r for r in data["items"] if r["pin_no"] == pin_no)


check("健康检查", lambda: ("status=" + jget("/health")["status"] + " db=" + jget("/health")["db"]))


def unauth():
    r = client.get("/api/inventory/board")
    assert r.status_code == 401, r.status_code
    return "未登录返回 401"


check("未登录拦截", unauth)


def login():
    d = jpost("/api/auth/login", {"username": "admin", "password": "admin123"})
    return "user=" + d["user"]["username"] + " role=" + d["user"]["role"]


def seed_basic():
    """验证库是空的，先建 admin 账号。"""
    from db import connect, now, transaction
    from werkzeug.security import generate_password_hash
    conn = connect()
    try:
        with transaction(conn):
            conn.execute("""INSERT OR IGNORE INTO system_user
                (username,password_hash,name,role,team_group,email,phone,active,created_at)
                VALUES('admin', ?, '系统管理员','admin','全体','','',1,?)""",
                         (generate_password_hash("admin123"), now()))
    finally:
        conn.close()
    return "admin 账号已建立"


check("初始化验证账号", seed_basic)
check("管理员登录", login)


def create_pin():
    d = jpost("/api/pins", {"pin_no": "VT-1.0", "spec": "验证针 Φ1.0", "safety_stock": 5,
                            "supplier": "验证供应商", "holder_no": "H-VT", "current_qty": 0})
    assert d["alert"]["level"] in ("LOW", "CRITICAL"), d
    assert d["alert"]["purchase_request_id"], d
    return "level=" + d["alert"]["level"] + " 采购建议#" + str(d["alert"]["purchase_request_id"])


check("新建PIN并触发低库存预警", create_pin)


def inbound():
    d = jpost("/api/inventory/transactions", {"pin_no": "VT-1.0", "change_type": "IN",
                                              "quantity": 12, "note": "采购到货"})
    assert d["transaction"]["balance_after"] == 12, d
    row = board_row("VT-1.0")
    assert row["current_qty"] == 12 and row["status"] == "OK", row
    return "现在库=12 状态=OK 入库量=" + str(row["in_qty"])


check("入库流水与看板联动", inbound)


def seal_init():
    jpost("/api/seals/transactions", {"change_type": "IN", "quantity": 100, "note": "封条采购"})
    expect(client.put("/api/seals/stock", json={"safety_stock": 10}))
    stock = jget("/api/seals/stock")
    assert stock["current_qty"] == 100 and stock["safety_stock"] == 10, stock
    return "封条库存=100 安全=10"


check("封条入库与安全阈值", seal_init)


def create_order():
    d = jpost("/api/orders", {"order_date": "2026-11-11", "team_group": "A班", "car_model": "车型X",
                              "holder_no": "H-VT", "box_name": "BOX-V1", "pin_no": "VT-1.0",
                              "quantity": 3, "reason": "针尖磨损", "tech_owner": "孙得凯",
                              "qc_owner": "鲁丽红"})
    global ORDER_ID
    ORDER_ID = d["item"]["order_id"]
    assert d["item"]["status"] == "PENDING", d
    return "工单=" + d["item"]["order_no"]


check("创建更换工单", create_order)


def complete():
    d = jpost(f"/api/orders/{ORDER_ID}/complete", {"qc_owner": "鲁丽红", "seal_qty": 1})
    assert d["order"]["status"] == "DONE", d
    assert d["transaction"]["balance_after"] == 9, d
    assert d["seal_record"]["source"] == "AUTO" and d["seal_record"]["related_order_id"] == ORDER_ID, d
    assert d["seal_transaction"]["balance_after"] == 99, d
    return "出库后=9 封条记录#" + str(d["seal_record"]["record_id"]) + " 封条余=99"


check("工单完成联动出库+封条记录", complete)


def low_again():
    d = jpost("/api/orders", {"pin_no": "VT-1.0", "quantity": 8, "holder_no": "H-VT",
                              "team_group": "A班", "tech_owner": "刘志超", "qc_owner": "鲁丽红",
                              "reason": "批量更换"})
    oid = d["item"]["order_id"]
    c = jpost(f"/api/orders/{oid}/complete", {"qc_owner": "鲁丽红"})
    assert c["transaction"]["balance_after"] == 1, c
    assert c["alert"]["level"] in ("LOW", "CRITICAL"), c
    row = board_row("VT-1.0")
    assert row["status"] in ("LOW", "CRITICAL") and row["alert"] is True, row
    return "现在库=1 预警=" + row["status"] + " 建议采购=" + str(row["suggest_qty"])


check("再次出库触发预警与采购建议", low_again)


def suggestions():
    d = jget("/api/inventory/purchase-suggestions")
    assert any(r["pin_no"] == "VT-1.0" for r in d["items"]), d
    alerts = jget("/api/inventory/alerts")["items"]
    assert any(a["pin_no"] == "VT-1.0" for a in alerts), alerts
    disp = jpost("/api/inventory/alerts/dispatch", {})
    assert disp["sent"] and disp["count"] >= 1, disp
    from config import OUTBOX_PATH
    assert OUTBOX_PATH.is_file(), OUTBOX_PATH
    return f"低库存 {d['total']} 项 / 预警日志 {len(alerts)} 条 / outbox 已落地"


check("预警日志与通知分发", suggestions)


def transactions_and_history():
    txs = jget("/api/inventory/transactions?pin_no=VT-1.0")["items"]
    assert any(t["change_type"] == "OUT" and t["quantity"] == 3 for t in txs), txs
    h = jget("/api/history?pin_no=VT-1.0")["items"]
    kinds = {r["record_type"] for r in h}
    assert {"ORDER", "TX", "SEAL"} <= kinds, (kinds, h[:3])
    return f"流水 {len(txs)} 条 / 追溯记录 {len(h)} 条 类型={sorted(kinds)}"


check("流水查询与多维历史追溯", transactions_and_history)


def reports():
    types = ["inventory_monthly", "replacement_monthly", "seal_monthly",
             "low_stock", "high_frequency", "dashboard"]
    out = []
    for t in types:
        d = jget(f"/api/reports?type={t}&period=month&date=2026-11-11")
        assert d["type"] == t and d["columns"] and isinstance(d["rows"], list), (t, d)
        out.append(f"{t}:{len(d['rows'])}行")
    k = jget("/api/reports/kpi?period=month&date=2026-11-11")
    assert len(k["cards"]) == 6 and "top_pins" in k, k
    return " ".join(out)


check("六类报表与KPI驾驶舱", reports)


def export_report_xlsx():
    r = client.get("/api/export/report?type=inventory_monthly&period=month&date=2026-11-11&format=xlsx")
    assert r.status_code == 200, r.status_code
    data = r.get_data()
    assert data[:2] == b"PK", data[:20]
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames, wb.sheetnames
    return f"sheets={wb.sheetnames} bytes={len(data)}"


check("标准报表导出 xlsx", export_report_xlsx)


def export_report_csv():
    r = client.get("/api/export/report?type=low_stock&format=csv")
    data = r.get_data()
    assert data.startswith(b"\xef\xbb\xbf"), data[:10]
    assert "PIN NO" in data.decode("utf-8-sig"), data[:200]
    return f"bytes={len(data)} 带BOM"


check("报表导出 CSV", export_report_csv)


def export_query():
    d = client.post("/api/export/query", json={"entity": "inventory", "format": "xlsx",
                                               "filters": {"keyword": "VT-1.0"}})
    assert d.status_code == 200, d.status_code
    wb = load_workbook(io.BytesIO(d.get_data()))
    assert len(wb.active["A"]) >= 1, wb.sheetnames
    c = client.post("/api/export/query", json={"entity": "history", "format": "csv",
                                               "filters": {"pin_no": "VT-1.0", "size": 100}})
    assert c.get_data().startswith(b"\xef\xbb\xbf"), c.get_data()[:10]
    return "自定义 xlsx + csv 均生成"


check("自定义查询结果集导出", export_query)


def backup():
    j = client.get("/api/export/backup?format=json&from=2026-01-01&to=2026-12-31")
    payload = json.loads(j.get_data())
    assert len(payload["tables"]) == 18, list(payload["tables"])  # 13 业务表 + operation_log + master_data + role_permission + holder_pin_config + app_settings
    assert any(r["pin_no"] == "VT-1.0" for r in payload["tables"]["pin_base_info"]), payload["tables"]["pin_base_info"]
    s = client.get("/api/export/backup?format=sql").get_data().decode("utf-8")
    assert "CREATE TABLE" in s and "INSERT OR REPLACE" in s and "COMMIT;" in s, s[:200]
    return f"JSON {len(payload['tables'])} 表 / SQL {len(s)} 字节"


check("原始数据备份 JSON/SQL", backup)


def attachment():
    r = client.post("/api/attachments/upload",
                    data={"file": (io.BytesIO(b"DAMAGED-PIN-PHOTO"), "broken_pin.txt"),
                          "related_type": "ORDER", "related_id": str(ORDER_ID)},
                    content_type="multipart/form-data")
    d = expect(r)
    fid = d["item"]["file_id"]
    files = jget(f"/api/attachments?related_type=ORDER&related_id={ORDER_ID}")["items"]
    assert any(f["file_id"] == fid for f in files), files
    down = client.get(f"/api/attachments/{fid}/download")
    assert down.get_data() == b"DAMAGED-PIN-PHOTO", down.get_data()
    return f"file_id={fid} 下载字节一致"


check("附件上传/关联/下载", attachment)


def ledger_import():
    wb = Workbook()
    ws = wb.active
    ws.title = "PIN台账"
    ws.append(["PIN 针库存台账 2026年11月"])
    ws.append(["序号", "PIN NO", "规格描述", "安全在库", "前月在库", "现在库", "供应商"])
    ws.append([1, "LT-9.9", "测试针 Φ9.9 长20mm", 3, 2, 7, "测试供应商"])
    ws.append([2, "LT-8.8", "测试针 Φ8.8 长18mm", 2, 1, 4, "测试供应商"])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    r = client.post("/api/import/ledger",
                    data={"file": (buf, "ledger.xlsx"), "initial_tx": "1"},
                    content_type="multipart/form-data")
    d = expect(r)
    assert d["created"] == 2 and d["failed"] == 0, d
    row = board_row("LT-9.9")
    assert row["current_qty"] == 7 and row["safety_stock"] == 3, row
    return f"导入 {d['created']} 个型号 表头行={d['header_row']} 现库={row['current_qty']}"


check("Excel台账导入(含标题行兼容)", ledger_import)


def actor_auto():
    # 前端即使伪造 operator，后端也强制写成登录账号
    d = jpost("/api/inventory/transactions", {"pin_no": "VT-1.0", "change_type": "IN",
                                              "quantity": 2, "operator": "伪造操作人",
                                              "note": "操作人自动带入验证"})
    assert d["transaction"]["operator"] == "系统管理员", d
    return "伪造值被覆盖为 " + d["transaction"]["operator"]


check("操作人按登录账号自动带入", actor_auto)


def multi_pin_batch():
    body = {"order_date": "2026-11-11", "team_group": "A班", "car_model": "车型X",
            "holder_no": "H-VT", "box_name": "BOX-V1", "tech_owner": "孙得凯",
            "qc_owner": "鲁丽红", "remark": "一次开盒换多种 PIN"}
    d = jpost("/api/orders/batch", {**body, "items": [
        {"pin_no": "VT-1.0", "quantity": 1, "reason": "针尖磨损"},
        {"pin_no": "LT-9.9", "quantity": 2, "reason": "接触不良"},
        {"pin_no": "LT-8.8", "quantity": 1, "reason": "定期更换"}]})
    assert d["count"] == 3 and d["batch_no"].startswith("BAT-"), d
    orders = jget(f"/api/orders?batch_no={d['batch_no']}&size=100")["items"]
    assert len(orders) == 3 and {o["pin_no"] for o in orders} == {"VT-1.0", "LT-9.9", "LT-8.8"}, orders

    # 同一批次重复 PIN NO 要被拒
    dup = client.post("/api/orders/batch", json={**body, "items": [
        {"pin_no": "VT-1.0", "quantity": 1}, {"pin_no": "VT-1.0", "quantity": 2}]})
    assert dup.status_code == 400, dup.status_code

    before = len(jget("/api/seals/records?size=1000")["items"])
    # 故意传 seal_qty=9，后端必须固定为 1
    c = jpost("/api/orders/batch-complete", {"batch_no": d["batch_no"],
                                             "qc_owner": "鲁丽红", "seal_qty": 9,
                                             "operator": "伪造操作人"})
    assert len(c["orders"]) == 3 and len(c["transactions"]) == 3, c
    assert all(o["status"] == "DONE" for o in c["orders"]), c["orders"]
    assert c["seal_record"]["seal_qty"] == 1, c["seal_record"]
    assert c["seal_transaction"]["quantity"] == 1, c["seal_transaction"]
    assert all(t["operator"] == "系统管理员" for t in c["transactions"]), c["transactions"]
    after = len(jget("/api/seals/records?size=1000")["items"])
    assert after - before == 1, (before, after)
    again = client.post("/api/orders/batch-complete", json={"batch_no": d["batch_no"]})
    assert again.status_code == 400, again.status_code
    return (f"{d['batch_no']} 3 个 PIN / 3 条出库流水 / 封条只生成 1 条且 seal_qty=1 "
            f"/ 封条记录 {before}→{after}")


check("多PIN批次整批完成只用1张封条", multi_pin_batch)


def negative_adjust():
    """盘点差异为短少时允许把账面库存调成负数；负库存不能再出库，但可入库补正。"""
    jpost("/api/pins", {"pin_no": "NEG-1.0", "spec": "负库存测试针", "safety_stock": 2,
                        "supplier": "测试供应商", "unit": "PCS"})
    jpost("/api/inventory/transactions", {"pin_no": "NEG-1.0", "change_type": "IN", "quantity": 5})
    d = jpost("/api/inventory/transactions", {"pin_no": "NEG-1.0", "change_type": "ADJUST",
                                              "quantity": -3, "note": "盘点短少"})
    tx = d["transaction"]
    assert tx["quantity"] == -3 and tx["balance_after"] == -3, tx
    row = board_row("NEG-1.0")
    assert row["current_qty"] == -3 and row["status"] == "CRITICAL", row

    # 负库存不允许继续出库
    bad = client.post("/api/inventory/transactions",
                      json={"pin_no": "NEG-1.0", "change_type": "OUT", "quantity": 1})
    assert bad.status_code == 400, bad.status_code
    # 盘点后库存留空要被拒
    miss = client.post("/api/inventory/transactions",
                       json={"pin_no": "NEG-1.0", "change_type": "ADJUST"})
    assert miss.status_code == 400, miss.status_code
    # 入库可把负数补正
    fix = jpost("/api/inventory/transactions", {"pin_no": "NEG-1.0", "change_type": "IN", "quantity": 10})
    assert fix["transaction"]["balance_after"] == 7, fix
    return "盘点后=-3 状态=严重不足 负库存拒绝出库 入库补正=7"


check("盘点调整允许负库存", negative_adjust)


def rollover():
    d = jpost("/api/inventory/rollover", {"ym": "2026-11"})
    assert d["snapshots"] >= 3, d
    snaps = jget("/api/inventory/month-snapshots?ym=2026-11")["items"]
    assert any(s["pin_no"] == "VT-1.0" for s in snaps), snaps
    return f"快照 {d['snapshots']} 条"


check("月度结转与快照", rollover)


def qc_readonly():
    jpost("/api/users", {"username": "qc01", "password": "qc123", "name": "QC验证员", "role": "qc"})
    client.post("/api/auth/logout")
    jpost("/api/auth/login", {"username": "qc01", "password": "qc123"})
    r = client.put("/api/pins/VT-1.0", json={"spec": "不该被修改"})
    assert r.status_code == 403, r.status_code
    client.post("/api/auth/logout")
    jpost("/api/auth/login", {"username": "admin", "password": "admin123"})
    return "QC 写操作 403 / 管理员恢复登录"


check("角色权限(QC只读)", qc_readonly)


def chinese_records():
    """界面/接口/Excel/CSV 中文记录：原始枚举保留并可回灌。"""
    import csv as csvmod
    from services.labels import label

    row = board_row("VT-1.0")
    assert row["status"] in ("OK", "LOW", "CRITICAL"), row
    assert row["status_label"] == label(row["status"]), row
    h = jget("/api/history?pin_no=VT-1.0")["items"]
    assert {r["record_type_label"] for r in h} <= {"更换工单", "库存流水", "封条记录"}, h[:3]
    txs = jget("/api/inventory/transactions?pin_no=VT-1.0")["items"]
    assert {t["change_type_label"] for t in txs} <= {"入库", "出库", "盘点调整"}, txs

    text = client.get("/api/export/report?type=inventory_monthly&format=csv").get_data().decode("utf-8-sig")
    rws = list(csvmod.reader(io.StringIO(text)))
    col = rws[0].index("状态")
    states = {r[col] for r in rws[1:] if len(r) > col}
    assert states and states <= {"正常", "低库存", "严重不足"}, states

    htext = client.post("/api/export/query", json={"entity": "history", "format": "csv",
                                                   "filters": {"pin_no": "VT-1.0", "size": 100}})
    hrws = list(csvmod.reader(io.StringIO(htext.get_data().decode("utf-8-sig"))))
    hcol = hrws[0].index("记录类型")
    kinds = {r[hcol] for r in hrws[1:] if len(r) > hcol}
    assert kinds and kinds <= {"更换工单", "库存流水", "封条记录"}, kinds

    ttext = client.post("/api/export/query", json={"entity": "transactions", "format": "csv",
                                                   "filters": {"pin_no": "VT-1.0", "size": 100}})
    trws = list(csvmod.reader(io.StringIO(ttext.get_data().decode("utf-8-sig"))))
    tcol = trws[0].index("变动类型")
    types = {r[tcol] for r in trws[1:] if len(r) > tcol}
    assert types and types <= {"入库", "出库", "盘点调整"}, types

    wb = load_workbook(io.BytesIO(client.get("/api/export/report?type=inventory_monthly&format=xlsx").get_data()))
    ws = wb.active
    headers = [c.value for c in ws[3]]
    xcol = headers.index("状态") + 1
    cells = [ws.cell(row=r, column=xcol).value for r in range(4, ws.max_row + 1)]
    cn = [v for v in cells if v in ("正常", "低库存", "严重不足", "OK", "LOW", "CRITICAL")]
    assert cn and all(v in ("正常", "低库存", "严重不足") for v in cn), cn

    # 原始备份仍写英文枚举，SQL/JSON 可直接回灌
    payload = json.loads(client.get("/api/export/backup?format=json").get_data())
    orders = payload["tables"]["pin_replacement_order"]
    assert any(o["status"] in ("PENDING", "DONE", "CANCELLED") for o in orders), orders[:2]
    return f"看板={row['status_label']} 追溯={sorted(kinds)} 流水={sorted(types)} Excel={sorted(set(cn))} 备份枚举保留"


check("中文记录(接口/页面数据/Excel/CSV)", chinese_records)


def backup_restore():
    """JSON 备份回灌：merge 模式按主键覆盖、保留库内备份之外的数据；replace 模式清空后整机恢复。"""
    # 1) 全库备份
    backup = json.loads(client.get("/api/export/backup?format=json").get_data())
    assert backup["format"] == "pin-inventory-backup", backup.keys()
    vt_before = {r["pin_no"] for r in backup["tables"]["pin_base_info"]}

    # 2) 备份后再新建一个型号（不在备份里），merge 导入后应保留
    jpost("/api/pins", {"pin_no": "VT-AFTER-BK", "spec": "备份后新建", "safety_stock": 1})
    # 3) 篡改一个型号的规格，merge 导入应按主键覆盖还原
    jpost("/api/inventory/transactions", {"pin_no": "VT-1.0", "change_type": "IN", "quantity": 1})
    r = client.post("/api/import/backup",
                    data={"file": (io.BytesIO(json.dumps(backup, ensure_ascii=False).encode("utf-8")), "bk.json"),
                          "mode": "merge"},
                    content_type="multipart/form-data")
    d = expect(r)
    assert d["mode"] == "merge" and d["inserted"] > 0, d
    assert "operation_log" in d["skipped_tables"], d  # 日志只导出不回灌
    pins_now = {x["pin_no"] for x in jget("/api/pins?size=1000")["items"]}
    assert "VT-AFTER-BK" in pins_now, "merge 模式不应删除备份之外的现有数据"
    assert vt_before <= pins_now, vt_before - pins_now

    # 4) replace 模式：清空后恢复，备份之后新建的数据应消失
    r = client.post("/api/import/backup",
                    data={"file": (io.BytesIO(json.dumps(backup, ensure_ascii=False).encode("utf-8")), "bk.json"),
                          "mode": "replace"},
                    content_type="multipart/form-data")
    d = expect(r)
    assert d["mode"] == "replace", d
    pins_after = {x["pin_no"] for x in jget("/api/pins?size=1000")["items"]}
    assert "VT-AFTER-BK" not in pins_after, "replace 模式应清空后恢复"
    assert vt_before <= pins_after, vt_before - pins_after

    # 5) 非 JSON / 非本系统文件要被拒
    bad = client.post("/api/import/backup",
                      data={"file": (io.BytesIO(b"not json"), "bk.json"), "mode": "merge"},
                      content_type="multipart/form-data")
    assert bad.status_code == 400, bad.status_code
    return f"merge 保留新数据 / replace 清空恢复 {d['inserted']} 行 / 非法文件 400"


check("备份导入(merge/replace)", backup_restore)


def operation_logs():
    """after_request 钩子自动记录写操作：人 / 模块 / 方法 / 状态码。"""
    d = jget("/api/logs?size=5")
    items = d["items"]
    assert d["total"] > 0 and items, d
    # 前面各步骤产生的写操作都被记录，且登录失败也会留痕
    r = client.post("/api/auth/login", json={"username": "admin", "password": "错误密码"})
    assert r.status_code == 401
    d2 = jget("/api/logs?module=auth&size=5")
    assert any(it["status_code"] == 401 for it in d2["items"]), d2["items"]
    # 工单创建人列按登录账号记录
    jpost("/api/orders/batch", {"order_date": "2026-11-11", "holder_no": "H-LOG",
                                "items": [{"pin_no": "VT-1.0", "quantity": 1}]})
    row = next(o for o in jget("/api/orders?size=1000")["items"] if o["holder_no"] == "H-LOG")
    assert row["created_by"] == "系统管理员", row
    # 关键字筛选
    d3 = jget("/api/logs?keyword=H-LOG&size=5")
    assert d3["total"] >= 1, d3
    # 日志导出实体可用（操作人/模块/动作写中文）
    r = client.post("/api/export/query", json={"entity": "logs", "format": "xlsx",
                                              "filters": {"keyword": "H-LOG", "size": 50}})
    assert r.status_code == 200 and len(r.get_data()) > 1000, r.status_code
    return f"日志 {d['total']} 条 / 登录失败留痕 / created_by={row['created_by']} / 导出可用"


check("操作日志自动记录", operation_logs)


def log_clear():
    """管理员可按日期清理，QC 无权清理。"""
    client.post("/api/auth/logout")
    jpost("/api/auth/login", {"username": "qc01", "password": "qc123"})
    r = client.delete("/api/logs", json={"before": "2026-11-11"})
    assert r.status_code == 403, r.status_code
    client.post("/api/auth/logout")
    jpost("/api/auth/login", {"username": "admin", "password": "admin123"})
    d = expect(client.delete("/api/logs", json={"before": "2000-01-01"}))  # 早于一切的日期：删 0 条
    assert d["deleted"] == 0, d
    return f"QC 清理 403 / 管理员按日期清理可用（删除 {d['deleted']} 条）"


check("日志清理权限", log_clear)


def master_data():
    """维护数据：手工新增 → 进表单候选 → 手录新值先待核实 → 二次确认后转已生效/可停用。"""
    types = jget("/api/master/types")["types"]
    assert {t["value"] for t in types} == {"HOLDER_NO", "BOX_NAME", "CAR_MODEL", "TEAM_GROUP", "REASON"}, types

    # 1) 维护页手工新增，立即可用
    item = jpost("/api/master", {"dict_type": "HOLDER_NO", "dict_value": "H-M001", "remark": "维护页新增"})["item"]
    assert item["status"] == "ACTIVE" and item["source"] == "MANUAL", item
    assert item["status_label"] == "已生效", item
    assert jget("/api/master?dict_type=HOLDER_NO&keyword=H-M001")["total"] == 1
    assert "H-M001" in jget("/api/meta/options")["holders"]

    # 2) 前端二次确认：确认后写入维护数据，来源记为表单录入
    conf = jpost("/api/master/confirm", {"items": [{"dict_type": "HOLDER_NO", "value": "H-NEW01"},
                                                   {"dict_type": "BOX_NAME", "value": "BOX-NEW"}]})
    assert conf["created"] == 2, conf
    opts = jget("/api/meta/options")
    assert "H-NEW01" in opts["holders"] and "BOX-NEW" in opts["boxes"], (opts["holders"][:5], opts["boxes"][:5])

    # 3) 不走二次确认直接建单：后端兜底登记为待核实，不静默变成已生效
    #    先把组别/车种/原因登记好，确保本节只检验 HOLDER NO 与盒子名两条新值
    jpost("/api/master/confirm", {"items": [{"dict_type": "TEAM_GROUP", "value": "生产一组"},
                                            {"dict_type": "CAR_MODEL", "value": "车型Y"},
                                            {"dict_type": "REASON", "value": "维护数据验证"}]})
    pin = jget("/api/pins?size=1")["items"][0]["pin_no"]
    before = jget("/api/master/pending")["total"]
    body = {"order_date": "2026-11-11", "team_group": "生产一组", "car_model": "车型Y",
            "holder_no": "H-AUTO99", "box_name": "BOX-AUTO", "reason": "维护数据验证",
            "items": [{"pin_no": pin, "quantity": 1, "reason": "维护数据验证"}]}
    jpost("/api/orders/batch", body)
    pend = jget("/api/master/pending")
    assert pend["total"] == before + 2, (before, pend["total"])  # HOLDER_NO + BOX_NAME 各 1 条
    values = {r["dict_value"] for r in pend["items"]}
    assert {"H-AUTO99", "BOX-AUTO"} <= values, values
    assert all(r["status"] == "PENDING" and r["source"] == "FORM" for r in pend["items"]), pend["items"][:2]

    # 4) 已登记过的值再建单不重复产生待核实
    jpost("/api/orders/batch", body)
    assert jget("/api/master/pending")["total"] == pend["total"]

    # 5) 核实：待核实 → 已生效，核对人按登录账号
    target = next(r for r in jget("/api/master/pending")["items"] if r["dict_value"] == "H-AUTO99")
    fixed = expect(client.put(f"/api/master/{target['id']}", json={"status": "ACTIVE"}))["item"]
    assert fixed["status"] == "ACTIVE" and fixed["confirmed_by"] == "系统管理员", fixed

    # 6) 停用：从候选里消失，但记录保留
    expect(client.delete(f"/api/master/{item['id']}"))
    assert "H-M001" not in jget("/api/meta/options")["holders"]
    assert jget("/api/master?dict_type=HOLDER_NO&status=ARCHIVED&keyword=H-M001")["total"] == 1

    # 7) 重名保护 + 非法类型
    r = client.post("/api/master", json={"dict_type": "HOLDER_NO", "dict_value": "H-NEW01"})
    assert r.status_code == 200  # 已存在时幂等返回，不报错也不重复插入
    r = client.post("/api/master", json={"dict_type": "BAD_TYPE", "dict_value": "x"})
    assert r.status_code in (400, 409), r.status_code

    # 8) 备份里带上维护数据
    backup = json.loads(client.get("/api/export/backup?format=json").get_data())
    assert "master_data" in backup["tables"] and len(backup["tables"]["master_data"]) >= 3

    return (f"类型 {len(types)} 类 / 手工新增生效 / 确认后入候选 / 兜底待核实 {before}→{pend['total']} / "
            f"核实与停用可用 / 备份含 {len(backup['tables']['master_data'])} 条")


check("维护数据(手工维护/新值待核实/二次确认生效)", master_data)


def database_backup_restore():
    """整库文件备份/还原：导出 .sqlite3 数据库文件，改数据后原样还原应完全回滚。"""
    import config
    from services import db_backup_service

    # 1) 直接导出数据库文件
    r = client.get("/api/export/backup?format=db")
    assert r.status_code == 200, r.status_code
    data = r.get_data()
    assert data[:16] == b"SQLite format 3\x00", data[:16]
    assert ".sqlite3" in r.headers.get("Content-Disposition", ""), r.headers.get("Content-Disposition")

    # 2) 备份文件能独立打开，且包含全部核心表
    bk = V_DIR / "db_backup_check.sqlite3"
    bk.write_bytes(data)
    info = db_backup_service.inspect(bk)
    assert len(info["tables"]) >= 17, info["tables"]
    before = info["counts"]["pin_base_info"]
    before_pins = {x["pin_no"] for x in jget("/api/pins?size=1000")["items"]}

    # 3) 备份之后改动数据，整库还原后改动应消失
    jpost("/api/pins", {"pin_no": "DBBK-TEMP-1", "spec": "还原验证", "safety_stock": 1})
    assert "DBBK-TEMP-1" in {x["pin_no"] for x in jget("/api/pins?size=1000")["items"]}
    d = expect(client.post("/api/import/backup",
                           data={"file": (io.BytesIO(data), "pin_inventory.sqlite3"), "mode": "database"},
                           content_type="multipart/form-data"))
    assert d["mode"] == "database" and d["operator"] == "系统管理员", d
    assert Path(d["restore_point"]).is_file(), d["restore_point"]
    assert {x["pin_no"] for x in jget("/api/pins?size=1000")["items"]} == before_pins
    assert db_backup_service.inspect(config.DB_PATH)["counts"]["pin_base_info"] == before

    # 4) 非法数据库文件要被拒
    bad = client.post("/api/import/backup",
                      data={"file": (io.BytesIO(b"NOT-A-DB"), "fake.sqlite3")},
                      content_type="multipart/form-data")
    assert bad.status_code == 400, bad.status_code
    assert client.get("/api/export/backup?format=json").status_code == 200
    assert client.get("/api/export/backup?format=sql").status_code == 200

    bk.unlink(missing_ok=True)
    return f"导出 {len(data)//1024}KB / {len(info['tables'])} 张表 / 整库还原回滚成功 / 还原点已留"


check("数据库文件备份与整库还原", database_backup_restore)


def config_excel_import():
    """针配置清单 Excel 批量导入：模板、表头识别、UPSERT、失败行与新值待核实。"""
    from openpyxl import Workbook
    from db import connect

    p = V_DIR / "cfg_import_verify.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "配置清单"
    ws.append(["针配置清单", None, None, None, None])
    ws.append(["车种", "HOLDER NO", "PIN NO", "使用数量", "备注"])
    conn = connect()
    pins = [r[0] for r in conn.execute("SELECT pin_no FROM pin_base_info WHERE is_deleted=0 LIMIT 2")]
    conn.close()
    ws.append(["车型VERIFY", "H-V01", pins[0], 3, "左侧"])
    ws.append(["车型VERIFY", "H-V01", pins[1] if len(pins) > 1 else pins[0], 4, ""])
    ws.append(["车型VERIFY", "H-V01", "未建档-XXX", 2, "应失败"])
    ws.append(["合计", None, None, None, None])
    wb.save(p)

    tpl = client.get("/api/configs/template")
    assert tpl.status_code == 200 and tpl.get_data()[:2] == b"PK", tpl.status_code

    def post_import(mode):
        with open(p, "rb") as f:
            return expect(client.post("/api/configs/import",
                                     data={"file": (io.BytesIO(f.read()), "cfg_verify.xlsx"), "mode": mode},
                                     content_type="multipart/form-data"))

    d = post_import("upsert")
    assert d["created"] == 2 and d["failed"] == 1, d
    assert d["has_header"] and d["header_row"] == 2 and d["sheet"] == "配置清单", d
    assert d["operator"] == "系统管理员", d
    assert any("未建档" in e["error"] for e in d["errors"]), d
    rows = jget("/api/configs?car_model=车型VERIFY&size=1000")["items"]
    assert len(rows) == 2, rows
    pend = jget("/api/master/pending")["items"]
    assert any(x["dict_value"] == "H-V01" and x["source"] == "IMPORT" for x in pend), pend

    d2 = post_import("upsert")
    assert d2["updated"] == 2 and d2["created"] == 0, d2
    d3 = post_import("skip")
    assert d3["skipped"] == 2, d3
    p.unlink(missing_ok=True)
    return f"模板 xlsx / 表头行 {d['header_row']} / 新增 2 覆盖 2 跳过 2 / 未建档行报错 / 新值待核实"


check("针配置清单 Excel 批量导入", config_excel_import)


def about_and_settings():
    """关于页信息与代理/加速设置落库；检查更新接口离线可用。"""
    info = jget("/api/about")["info"]
    assert info["version"] and info["tables"] >= 18 and "verify.sqlite3" in info["db_path"], info
    assert info["python"] and info["sqlite"] and info["port"] == 5800, info

    s = expect(client.put("/api/update/settings", json={
        "repo_url": "https://github.com/z91772524-ai/pojia-next/", "repo_branch": "main",
        "proxy_enabled": "1", "proxy_ip": "127.0.0.1", "proxy_port": "7890",
        "proxy_user": "u1", "proxy_password": "secret123",
        "mirror_enabled": "1", "mirror_prefix": "https://mirror.example.com",
        "timeout": "3", "concurrent": "2"}))["settings"]
    assert s["proxy_ip"] == "127.0.0.1" and s["proxy_port"] == "7890", s
    assert s["mirror_prefix"] == "https://mirror.example.com/", s  # 自动补 /
    assert s["proxy_password"] == "******" and s["concurrent"] == "2", s
    assert jget("/api/update/settings")["settings"]["timeout"] == "3"

    # 备份里代理密码脱敏，且回灌不会覆盖当前密码
    bk = json.loads(client.get("/api/export/backup?format=json").get_data())
    pw = [r for r in bk["tables"]["app_settings"] if r["key"] == "proxy_password"]
    assert pw and pw[0]["value"] == "******", pw
    expect(client.post("/api/import/backup",
                       data={"file": (io.BytesIO(json.dumps(bk, ensure_ascii=False).encode("utf-8")), "bk.json"),
                             "mode": "merge"}, content_type="multipart/form-data"))
    assert jget("/api/update/settings")["settings"]["proxy_password"] == "******"

    assert client.put("/api/update/settings", json={"repo_url": "http://bad"}).status_code == 400
    assert client.put("/api/update/settings", json={"concurrent": "99"}).status_code == 400
    client.post("/api/auth/logout")
    jpost("/api/auth/login", {"username": "qc01", "password": "qc123"})
    assert client.get("/api/update/settings").status_code == 403
    assert client.get("/api/update/check").status_code == 403
    client.post("/api/auth/logout")
    jpost("/api/auth/login", {"username": "admin", "password": "admin123"})

    r = client.get("/api/update/check")
    assert r.status_code == 200, r.status_code
    d = r.get_json()
    assert "online" in d and "checked_at" in d and d["repo_url"].startswith("https://github.com/"), d
    return f"版本 {info['version']} / {info['tables']} 表 / 代理+加速落库 / 密码脱敏 / QC 403 / 检查更新 {('在线' if d['online'] else '离线可降级')}"


check("关于页面与更新设置", about_and_settings)


def environment_badge():
    """/api/about 的运行模式标识与启动方式自检（开发态 / 临时切生产态）。"""
    import config
    d = expect(client.get("/api/about"))["info"]["environment"]
    assert d["mode"] == "development" and d["label"] == "开发环境", d
    assert d["wsgi"] == "Flask 开发服务器 (app.run)", d["wsgi"]
    assert len(d["checks"]) >= 5 and d["ok"] is True, d["checks"]
    old, buf, stdout = config.PROD, io.StringIO(), sys.stdout
    try:
        config.PROD = True
        sys.stdout = buf
        p = expect(client.get("/api/about"))["info"]["environment"]
    finally:
        sys.stdout = stdout
        config.PROD = old
    assert p["mode"] == "production" and p["label"] == "生产环境", p
    assert any(c["label"] == "会话密钥" and c["ok"] is False for c in p["checks"]), p["checks"]
    return f"开发/生产两态 / {len(d['checks'])} 项自检 / 弱密钥标红 / 生产态不符项 {sum(1 for c in p['checks'] if not c['ok'])}"


check("运行模式标识与启动自检", environment_badge)


def update_check_diagnostics():
    """检查更新：私有仓库令牌、git 数据源降级、404/403 中文可读提示。"""
    import urllib.error
    from services import update_service as u
    m404 = u._check_error(urllib.error.HTTPError("https://api.github.com", 404, "Not Found", None, None))
    m403 = u._check_error(urllib.error.HTTPError("https://api.github.com", 403, "rate limit", None, None))
    assert "私有仓库" in m404 and "PIN_GITHUB_TOKEN" in m404, m404
    assert "限流" in m403, m403
    h = u._auth_headers()
    if u._github_token():
        assert h.get("Authorization", "").startswith("Bearer "), h
    d = expect(client.get("/api/update/check"))
    if d["online"]:
        assert d["latest_sha"] and d["source"] in ("git-ls-remote", "github-api"), d
    else:
        assert d.get("error") and "HTTP Error" not in d["error"], d
    return f"数据源 {d['source']} / sha {(d.get('latest_sha') or '')[:12]} / 404+403 可读 / 令牌挂载"


check("检查更新数据源与错误诊断", update_check_diagnostics)


def retention_policy():
    """保留策略：造 7 份快照 keep=3，应删最旧 4 份、留最新 3 份；keep=0 不裁剪。"""
    from services import retention
    d = V_DIR / "retention_check"
    d.mkdir(parents=True, exist_ok=True)
    for f in d.iterdir():
        if f.is_file():
            f.unlink()
    base = 1_700_000_000
    made = []
    for i in range(7):
        p = d / f"pin_inventory_backup_20261111_20{i:02d}{i:02d}.sqlite3"
        p.write_bytes(b"SQLite format 3\x00" + bytes([i]))
        t = base + i * 60
        os.utime(p, (t, t))  # 明确错开 mtime，避免同一秒内靠文件名兜底
        made.append(p)
    removed = retention.prune(d, "pin_inventory_backup_", ".sqlite3", 3)
    assert len(removed) == 4, removed
    left = sorted(f.name for f in d.iterdir() if f.is_file())
    assert left == sorted(f.name for f in made[-3:]), left
    # 关闭策略：一份都不删
    assert retention.prune(d, "pin_inventory_backup_", ".sqlite3", 0) == []
    assert len(list(d.iterdir())) == 3
    for f in d.iterdir():
        if f.is_file():
            f.unlink()
    d.rmdir()
    return "7 份→保留 3 份(删 4)，keep=0 禁用生效"


check("备份文件保留策略", retention_policy)


def logout():
    client.post("/api/auth/logout")
    r = client.get("/api/inventory/board")
    assert r.status_code == 401, r.status_code
    return "登出后 401"


check("登出会话失效", logout)


def production_readiness():
    """就绪探针 + 生产加固头/请求 ID/结构化日志（临时开 PROD，测完还原）。"""
    import config
    r = expect(client.get("/ready"))
    assert r["status"] == "ready", r
    old, buf, stdout = config.PROD, io.StringIO(), sys.stdout
    try:
        config.PROD = True
        sys.stdout = buf
        resp = client.get("/")
    finally:
        sys.stdout = stdout
        config.PROD = old
    assert resp.status_code == 200
    for h in ("X-Request-ID", "X-Content-Type-Options", "X-Frame-Options",
              "Referrer-Policy", "Content-Security-Policy"):
        assert resp.headers.get(h), h
    assert len(resp.headers["X-Request-ID"]) == 12
    assert '"event": "http_request"' in buf.getvalue(), buf.getvalue()[:200]
    return "ready=200 / 5 安全头 / 12位请求ID / JSON 访问日志"


check("生产模式就绪探针与安全头", production_readiness)


def production_preflight():
    import serve
    bad = serve.preflight()
    assert bad["ok"] is False and any("PIN_SECRET_KEY" in p for p in bad["problems"]), bad
    good = serve.preflight(allow_insecure=True)
    assert good["ok"] is True and good["threads"] >= 2, good
    os.environ.pop("PIN_PROD", None)
    return f"无密钥拦截 / 放行后 {good['listen']} threads={good['threads']}"


check("生产启动器预检", production_preflight)


def startup_scripts():
    """一键启动脚本：bat/sh 双份齐全、五个动作、spawn 辅助与 env 模板。"""
    root = Path(__file__).resolve().parent.parent
    bat = root / "deploy" / "start_prod.bat"
    sh = root / "deploy" / "start_prod.sh"
    spawn = root / "deploy" / "_spawn.py"
    env_bat = root / "deploy" / "env.example.bat"
    env_sh = root / "deploy" / "env.example.sh"
    for p in (bat, sh, spawn, env_bat, env_sh):
        assert p.is_file(), f"缺少文件: {p.name}"
    btxt = bat.read_text(encoding="utf-8", errors="replace")
    stxt = sh.read_text(encoding="utf-8", errors="replace")
    for act in ("check", "install", "start", "daemon", "stop"):
        assert act in btxt, f"bat 缺动作: {act}"
        assert act in stxt, f"sh 缺动作: {act}"
    assert "_spawn.py" in btxt and "_spawn.py" in stxt, "未接入后台辅助"
    assert "PIN_SECRET_KEY" in (env_bat.read_text() + env_sh.read_text()), "env 模板缺密钥项"
    assert "deploy/env.local.sh" in (root / ".gitignore").read_text(), "gitignore 未忽略本地 sh 环境"
    return "bat/sh 五动作齐全 + _spawn 辅助 + env 模板 + gitignore"


check("生产一键启动脚本(bat/sh)", startup_scripts)

print("\nRESULT: %d/%d PASS" % (TOTAL[0] - len(FAILED), TOTAL[0]))
if FAILED:
    print("FAILED:", ", ".join(FAILED))
    sys.exit(1)

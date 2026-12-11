"""演示数据：python scripts/seed_demo.py [--reset]
--reset 会重建数据库（删除 pin_inventory.sqlite3 及其 WAL/SHM）。"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from db import connect, init_db, scalar, transaction
from services import (alert_service, inventory_service, order_service,
                      personnel_service, pin_service, seal_service)

PINS = [
    ("S105A5-1.0", "直针 Φ1.0 / 长15mm / 镀金", 2, "华精探针", "H-01", 12, 10, [("2026-10-06 09:20:00", 8), ("2026-11-03 10:05:00", 4)]),
    ("A1205-1.5", "弹簧针 Φ1.5 / 长18mm", 3, "华精探针", "H-02", 2, 4, [("2026-10-06 09:30:00", 2)]),
    ("S105A5-1.2", "直针 Φ1.2 / 长15mm / 镀金", 2, "东和精密", "H-03", 8, 6, [("2026-10-12 14:00:00", 5), ("2026-11-02 08:40:00", 3)]),
    ("B2301-2.0", "大电流针 Φ2.0 / 长20mm", 4, "东和精密", "H-04", 1, 5, [("2026-10-12 14:10:00", 1)]),
    ("C3308-0.8", "细针 Φ0.8 / 长12mm", 5, "三协电子", "H-05", 20, 18, [("2026-10-20 11:00:00", 12), ("2026-11-06 15:30:00", 8)]),
    ("D4410-1.0", "直针 Φ1.0 / 长22mm", 2, "三协电子", "H-06", 0, 3, []),
    ("E5502-1.5", "弹簧针 Φ1.5 / 长16mm", 3, "华精探针", "H-07", 9, 7, [("2026-10-24 16:20:00", 5), ("2026-11-08 09:10:00", 4)]),
    ("F6612-2.5", "大电流针 Φ2.5 / 长25mm", 2, "东和精密", "H-08", 6, 4, [("2026-11-01 13:00:00", 6)]),
]

PERSONNEL = [
    ("孙得凯", "TECH", "A班"), ("刘志超", "TECH", "A班"), ("王海涛", "TECH", "B班"),
    ("陈明", "TECH", "C班"), ("鲁丽红", "QC", "A班"), ("杨佳丽", "QC", "B班"),
    ("周敏", "QC", "C班"), ("A班", "GROUP", "A班"), ("B班", "GROUP", "B班"), ("C班", "GROUP", "C班"),
]

USERS = [
    ("admin", "admin123", "系统管理员", "admin", "全体"),
    ("sundekai", "123456", "孙得凯", "technician", "A班"),
    ("lulihong", "123456", "鲁丽红", "qc", "A班"),
]

ORDERS = [
    ("2026-10-13", "A班", "车型X", "H-01", "BOX-A1", "S105A5-1.0", 2, "针尖磨损", "孙得凯", "鲁丽红"),
    ("2026-10-21", "B班", "车型Y", "H-03", "BOX-B2", "S105A5-1.2", 1, "接触不良", "王海涛", "杨佳丽"),
    ("2026-11-02", "A班", "车型X", "H-01", "BOX-A1", "S105A5-1.0", 1, "针体弯曲", "刘志超", "鲁丽红"),
    ("2026-11-05", "C班", "车型Z", "H-05", "BOX-C3", "C3308-0.8", 3, "定期更换", "陈明", "周敏"),
    ("2026-11-08", "A班", "车型X", "H-07", "BOX-A2", "E5502-1.5", 2, "弹簧失效", "孙得凯", "鲁丽红"),
    ("2026-11-10", "B班", "车型Y", "H-08", "BOX-B1", "F6612-2.5", 1, "针尖烧蚀", "王海涛", "杨佳丽"),
    ("2026-11-11", "A班", "车型X", "H-03", "BOX-A3", "S105A5-1.2", 2, "待领用", "刘志超", "鲁丽红"),
    ("2026-11-11", "C班", "车型Z", "H-05", "BOX-C1", "C3308-0.8", 1, "待领用", "陈明", "周敏"),
]


def seed(reset=False):
    if reset:
        for suffix in ("", "-wal", "-shm"):
            Path(str(config.DB_PATH) + suffix).unlink(missing_ok=True)
    init_db()
    conn = connect()
    if not reset and scalar(conn, "SELECT COUNT(*) FROM pin_base_info") > 0:
        print("数据库已有数据，跳过种子导入。需要重建请加 --reset")
        conn.close()
        return
    # 1. 基础数据：先建型号（库存置 0），再用带日期的 IN 流水还原真实期初
    for pin_no, spec, safety, supplier, holder, target, prev, _ in PINS:
        with transaction(conn):
            pin_service.upsert_pin(conn, {"pin_no": pin_no, "spec": spec, "safety_stock": safety,
                                          "supplier": supplier, "holder_no": holder,
                                          "prev_month_qty": prev, "current_qty": 0})
    for p in PINS:
        pin_no, batches = p[0], p[7]
        with transaction(conn):
            for tx_time, qty in batches:
                inventory_service.write_transaction(conn, {
                    "pin_no": pin_no, "change_type": "IN", "quantity": qty,
                    "tx_time": tx_time, "operator": "台账导入", "note": "期初/采购到货"})

    # 2. 人员、组别、用户
    for name, role_type, group in PERSONNEL:
        personnel_service.create_personnel(conn, {"name": name, "role_type": role_type, "team_group": group})
    for username, pwd, name, role, group in USERS:
        personnel_service.create_user(conn, {"username": username, "password": pwd, "name": name,
                                             "role": role, "team_group": group})

    # 3. 封条库存
    seal_service.set_safety(conn, 30)
    seal_service.apply_transaction(conn, {"change_type": "IN", "quantity": 200,
                                          "operator": "封条管理员", "tx_time": "2026-10-01 08:00:00",
                                          "note": "封条采购入库"})

    # 4. 工单：前 6 条完成（联动出库 + 封条），后 2 条留待处理
    for i, (d, group, car, holder, box, pin_no, qty, reason, tech, qc) in enumerate(ORDERS):
        o = order_service.create_order(conn, {"order_date": d, "team_group": group, "car_model": car,
                                              "holder_no": holder, "box_name": box, "pin_no": pin_no,
                                              "quantity": qty, "reason": reason, "tech_owner": tech,
                                              "qc_owner": qc})
        if i < 6:
            order_service.complete_order(conn, o["order_id"], {"operator": tech, "qc_owner": qc,
                                                               "finish_date": d, "seal_qty": 1})

    # 5. 全量评估一次预警，生成采购建议与通知
    with transaction(conn):
        for p in PINS:
            alert_service.evaluate(conn, p[0], "seed")
    counts = {
        "pins": scalar(conn, "SELECT COUNT(*) FROM pin_base_info"),
        "transactions": scalar(conn, "SELECT COUNT(*) FROM inventory_transaction"),
        "orders": scalar(conn, "SELECT COUNT(*) FROM pin_replacement_order"),
        "seals": scalar(conn, "SELECT COUNT(*) FROM seal_usage_record"),
        "alerts": scalar(conn, "SELECT COUNT(*) FROM alert_log"),
        "requests": scalar(conn, "SELECT COUNT(*) FROM purchase_request"),
        "users": scalar(conn, "SELECT COUNT(*) FROM system_user"),
    }
    print("SEED OK:", counts)
    conn.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true")
    seed(ap.parse_args().reset)

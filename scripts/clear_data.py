# -*- coding: utf-8 -*-
"""
清除业务数据。清库前强制做 VACUUM INTO 备份，失败即中止。

用法:
  python scripts/clear_data.py                # 清业务数据，保留 PIN 档案/字典/人员/账号
  python scripts/clear_data.py --scope all    # 连 PIN 档案/库存/字典/人员一起清，只留账号
  python scripts/clear_data.py --backup-dir D:\\bak  # 指定备份目录
"""
import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from db import connect, transaction  # noqa: E402
from services import retention  # noqa: E402
import config  # noqa: E402

# 业务流水表：清数据时整表清空并重置自增。
# 顺序=子表在前：seal_usage_record 引用 pin_replacement_order，必须先删引用方，
# 否则 DELETE 触发 FOREIGN KEY constraint failed。
BUSINESS_TABLES = [
    "attachment",                 # 附件
    "operation_log",               # 操作日志
    "alert_log",                   # 预警记录
    "purchase_request",            # 采购申请
    "seal_transaction",            # 封条流水
    "seal_usage_record",           # 封条使用记录（引用工单，先删）
    "inventory_month_snapshot",    # 月度快照
    "inventory_transaction",       # 库存流水
    "pin_replacement_order",       # 更换工单（最后删，前面的表引用它）
]

# --scope all 时追加的基础数据表（账号 system_user 永不删）
BASE_TABLES = [
    "pin_base_info",              # PIN 档案
    "pin_inventory",              # 库存（行随档案删）
    "master_data",                # 维护字典
    "holder_pin_config",          # 针配置清单
    "app_settings",               # 系统设置（代理/加速/仓库参数、更新状态）
    "personnel",                  # 人员
]


def make_backup(backup_dir: Path) -> Path:
    """VACUUM INTO 在线备份：WAL 模式下无需停服即可拿到一致快照。"""
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = backup_dir / f"pin_inventory_backup_{stamp}.sqlite3"
    conn = connect()
    conn.execute("VACUUM INTO ?", (str(dest),))
    return dest


def clear_uploads(upload_dir: Path) -> int:
    """附件记录清了，物理文件也要清，避免留下孤儿文件。"""
    n = 0
    if upload_dir.exists():
        for f in upload_dir.iterdir():
            if f.is_file():
                f.unlink()
                n += 1
    return n


def main():
    ap = argparse.ArgumentParser(description="清除业务数据（先备份）")
    ap.add_argument("--scope", choices=["business", "all"], default="business",
                    help="business=只清流水/工单/日志；all=连档案/字典/人员一起清")
    ap.add_argument("--backup-dir", default=str(ROOT / "data" / "backups"),
                    help="备份文件目录，默认 data/backups")
    args = ap.parse_args()

    db_path = Path(config.DB_PATH)
    if not db_path.exists():
        print(f"数据库不存在: {db_path}")
        sys.exit(1)

    # 第一步：备份，失败直接退出不动数据
    backup = make_backup(Path(args.backup_dir))
    size_kb = backup.stat().st_size // 1024
    print(f"[备份完成] {backup}  ({size_kb} KB)")
    # 保留策略：快照只增不减会长期占用磁盘，裁剪到最近 N 份
    removed = retention.prune(Path(args.backup_dir), "pin_inventory_backup_", ".sqlite3",
                              config.BACKUP_KEEP)
    if removed:
        print(f"[备份清理] 删除 {len(removed)} 份旧快照: " + ", ".join(removed))

    tables = list(BUSINESS_TABLES)
    if args.scope == "all":
        tables += BASE_TABLES
    # pin_inventory 在 business 模式下不清行，只把数量归零（行挂在档案上，删了档案查询会报缺行）
    if args.scope == "business":
        tables = [t for t in tables if t != "pin_inventory"]

    conn = connect()
    cleared = {}
    with transaction(conn):
        for t in tables:
            cur = conn.execute(f"DELETE FROM {t}")
            cleared[t] = cur.rowcount
            # 重置自增，让 ID 从 1 重新开始（sqlite_sequence 没有该表时会报错，忽略）
            try:
                conn.execute("DELETE FROM sqlite_sequence WHERE name = ?", (t,))
            except Exception:
                pass
        if args.scope == "business":
            # 库存数量归零，与流水清空保持账实一致
            conn.execute("UPDATE pin_inventory SET current_qty = 0, prev_month_qty = 0, updated_at = ?",
                         (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),))
            # 封条现存量归零，安全库存保留
            conn.execute("UPDATE seal_stock SET current_qty = 0, updated_at = ?",
                         (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),))
        else:
            conn.execute("UPDATE seal_stock SET current_qty = 0, updated_at = ?",
                         (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),))

    # 附件物理文件在事务外清：文件系统不支持回滚，记录已删，文件孤儿无害
    n_files = clear_uploads(Path(config.UPLOAD_DIR))

    print(f"[清除完成] scope={args.scope}  附件文件 {n_files} 个")
    for t, n in cleared.items():
        print(f"  {t:28s} 删除 {n} 行")
    print("[保留] system_user（账号）；business 模式另保留 pin_base_info / pin_inventory / master_data / personnel / seal_stock 安全库存")
    print(f"[回滚方法] 将 {backup} 复制为 {db_path} 即可还原")


if __name__ == "__main__":
    main()

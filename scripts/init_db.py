"""建库/升级：python scripts/init_db.py [--db PATH]"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from db import connect, init_db, scalar


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="", help="数据库路径，缺省用 PIN_DB_PATH 环境变量")
    args = ap.parse_args()
    if args.db:
        config.DB_PATH = Path(args.db).resolve()
    path = init_db()
    conn = connect()
    try:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        print("DB:", path)
        print("TABLES(%d):" % len(tables), ", ".join(tables))
        print("PIN COUNT:", scalar(conn, "SELECT COUNT(*) FROM pin_base_info"))
    finally:
        conn.close()


if __name__ == "__main__":
    main()

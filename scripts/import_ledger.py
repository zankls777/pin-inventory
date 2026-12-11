"""台账导入 CLI：python scripts/import_ledger.py --file 台账.xlsx [--sheet Sheet1] [--initial-tx]"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db import connect, init_db
from services import import_service


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True, help="台账 .xlsx/.xlsm/.csv 路径")
    ap.add_argument("--sheet", default=None, help="工作表名，缺省自动找含 PIN NO 表头的 sheet")
    ap.add_argument("--initial-tx", action="store_true", help="为新导入型号按期初数量生成 IN 流水")
    ap.add_argument("--db", default="")
    args = ap.parse_args()
    if args.db:
        import config
        config.DB_PATH = Path(args.db).resolve()
    init_db()
    conn = connect()
    try:
        result = import_service.import_ledger(conn, args.file, args.sheet, args.initial_tx, "cli")
    finally:
        conn.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["failed"]:
        sys.exit(2)


if __name__ == "__main__":
    main()

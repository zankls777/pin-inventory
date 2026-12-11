"""SQLite 连接层：每请求一连接，WAL + 外键 + 显式事务。"""
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime

from flask import g

import config


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today():
    return datetime.now().strftime("%Y-%m-%d")


def connect(path=None):
    conn = sqlite3.connect(str(path or config.DB_PATH), timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def _table_ddl(conn, table):
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    return (row[0] or "") if row else ""


def _rebuild_legacy(conn, table, legacy_marker):
    """SQLite 改不了 CHECK 约束：老库按「建新表 → 拷数据 → 换名」升级，幂等。

    legacy_marker 是旧 DDL 里独有的片段，命中才重建；新库/已升级库直接跳过。
    这两张表没有被其它表的外键引用，换表不会破坏引用关系。
    """
    ddl = _table_ddl(conn, table)
    if not ddl or legacy_marker not in ddl:
        return False
    schema_text = config.SCHEMA_PATH.read_text(encoding="utf-8")
    m = re.search(r"CREATE TABLE IF NOT EXISTS %s \(.*?\n\);" % re.escape(table), schema_text, re.S)
    if not m:
        return False
    new_ddl = m.group(0).replace(f"CREATE TABLE IF NOT EXISTS {table}",
                                 f"CREATE TABLE {table}__new", 1)
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    col_list = ", ".join(cols)
    conn.execute("PRAGMA foreign_keys = OFF")  # 重建期间关外键，避免 DROP 触发级联检查
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(f"DROP TABLE IF EXISTS {table}__new")
        conn.execute(new_ddl)
        conn.execute(f"INSERT INTO {table}__new({col_list}) SELECT {col_list} FROM {table}")
        conn.execute(f"DROP TABLE {table}")
        conn.execute(f"ALTER TABLE {table}__new RENAME TO {table}")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    return True


def init_db(path=None):
    """幂等建库；schema.sql 全部使用 IF NOT EXISTS。"""
    config.ensure_dirs()
    conn = connect(path)
    try:
        conn.executescript(config.SCHEMA_PATH.read_text(encoding="utf-8"))
        # 幂等迁移：老库补 batch_no 列；索引必须在列就绪后建，否则旧库 executescript 会中断
        cols = {r[1] for r in conn.execute("PRAGMA table_info(pin_replacement_order)")}
        if "batch_no" not in cols:
            conn.execute("ALTER TABLE pin_replacement_order ADD COLUMN batch_no TEXT NOT NULL DEFAULT ''")
        if "created_by" not in cols:  # 工单创建人列（按登录账号自动记录）
            conn.execute("ALTER TABLE pin_replacement_order ADD COLUMN created_by TEXT NOT NULL DEFAULT ''")
        if "pin_needle_no" not in cols:  # 工单明细行录入的 PIN 针实物编号
            conn.execute("ALTER TABLE pin_replacement_order ADD COLUMN pin_needle_no TEXT NOT NULL DEFAULT ''")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_order_batch ON pin_replacement_order(batch_no)")
        # 盘点允许负库存：老库的 CHECK(current_qty>=0) / CHECK(quantity>=0) 需要重建表才能放开
        rebuilt = _rebuild_legacy(conn, "pin_inventory", "current_qty >= 0")
        rebuilt = _rebuild_legacy(conn, "inventory_transaction", "quantity >= 0") or rebuilt
        if rebuilt:
            # 重建会连带丢掉表上的索引，按 schema.sql 补回（全是 IF NOT EXISTS）
            conn.executescript(config.SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.execute(
            "INSERT OR IGNORE INTO seal_stock(id, current_qty, safety_stock, updated_at) VALUES(1, 0, 0, ?)",
            (now(),),
        )
        # 主数据维护表首次建立时，从历史工单回填已有取值，避免维护页空白。
        # 只在整表为空时执行，之后一切以人工维护为准，不再自动覆盖。
        if conn.execute("SELECT COUNT(*) FROM master_data").fetchone()[0] == 0:
            from services import master_service
            master_service.backfill_from_history(conn)
        # 页签权限表首次建立时按默认矩阵播种，之后以页面配置为准
        from services import permission_service
        permission_service.ensure_seed(conn)
        # 新增页签时给默认角色放行一次，避免老库升级后菜单里看不到新页面
        for tab in config.TAB_KEYS:
            permission_service.ensure_tab(
                conn, tab, [r for r, tabs in config.ROLE_TABS_DEFAULT.items() if tab in tabs])
    finally:
        conn.close()
    return str(path or config.DB_PATH)


@contextmanager
def transaction(conn):
    """BEGIN IMMEDIATE 抢写锁，避免并发出库把库存扣成负数。"""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def all_rows(conn, sql, args=()):
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def one_row(conn, sql, args=()):
    r = conn.execute(sql, args).fetchone()
    return dict(r) if r is not None else None


def scalar(conn, sql, args=(), default=0):
    r = conn.execute(sql, args).fetchone()
    v = r[0] if r is not None else None
    return default if v is None else v

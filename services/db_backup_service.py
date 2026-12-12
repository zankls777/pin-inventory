"""整库备份/还原：直接导出 SQLite 数据库文件，恢复时用同一个文件整库覆盖。

备份走 SQLite 在线备份 API（一致性快照，含 WAL 中已提交的数据），不需要停服务；
恢复把上传库作为 source 覆盖当前库全部页，随后跑幂等 init_db 补齐老备份缺的表/列。
"""
import sqlite3
from datetime import datetime
from pathlib import Path

import config
from db import connect, init_db, now
from services import retention

DB_EXTS = (".sqlite3", ".sqlite", ".db")
MIME = "application/x-sqlite3"
# 还原时至少要有这些核心表，避免把任意 SQLite 文件当备份灌进系统
REQUIRED_TABLES = ("pin_base_info", "pin_inventory", "system_user", "pin_replacement_order")


def _stamp():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def backup_bytes(conn):
    """在线备份到临时文件再读成 bytes；产物是完整单库文件，不依赖 -wal/-shm。"""
    import tempfile
    with tempfile.TemporaryDirectory(prefix="pin_bk_") as d:
        path = Path(d) / "pin_inventory.sqlite3"
        dst = sqlite3.connect(str(path))
        try:
            conn.backup(dst)  # source=当前库，dest=空文件；dest 被完整写入
        finally:
            dst.close()
        data = path.read_bytes()
    return data, f"pin_inventory_{_stamp()}.sqlite3", MIME


def _ro(path):
    # URI 只读打开：校验/读取过程不会在备份文件旁生成 -wal/-shm
    return sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)


def inspect(path):
    """校验文件头、完整性、必需表，并统计各表行数。"""
    with open(path, "rb") as f:
        head = f.read(16)
    if head != b"SQLite format 3\x00":
        raise ValueError("不是 SQLite 数据库文件（文件头不匹配）")
    conn = _ro(path)
    try:
        state = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if state != "ok":
            raise ValueError(f"数据库文件损坏: {state}")
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        missing = [t for t in REQUIRED_TABLES if t not in tables]
        if missing:
            raise ValueError("不是本系统的数据库备份，缺少核心表: " + ", ".join(missing))
        counts = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
        return {"tables": tables, "counts": counts}
    finally:
        conn.close()


def restore(path, operator=""):
    """整库还原：留还原点 → 上传库覆盖当前库 → 幂等补齐表结构。"""
    info = inspect(path)
    config.ensure_dirs()

    # 1. 当前库留一份可回滚的还原点（同样是一致性快照，落到 exports/）
    point = config.EXPORT_DIR / f"restore_point_{_stamp()}.sqlite3"
    src = connect()
    try:
        dst = sqlite3.connect(str(point))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()

    # 2. 覆盖：sqlite3_backup 会替换目标库全部页，等价于文件级直接还原
    source = _ro(path)
    dest = connect()
    try:
        source.backup(dest)
        # 目标库是 WAL 模式：把备份内容落回主文件并截断残留 WAL
        dest.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        source.close()
        dest.close()

    # 3. 老备份可能缺新表/新列：幂等迁移补齐，不改动还原进来的数据
    init_db()
    # 还原点只增不减 → 裁剪到配置份数（刚生成的这份 mtime 最新，必被保留）
    removed = retention.prune(config.EXPORT_DIR, "restore_point_", ".sqlite3",
                              config.RESTORE_POINT_KEEP)
    return {"mode": "database", "operator": operator, "restored_at": now(),
            "restore_point": str(point), "tables": len(info["tables"]),
            "counts": info["counts"], "source": Path(path).name,
            "pruned": removed}

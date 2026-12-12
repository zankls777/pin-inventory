"""备份文件保留策略：按目录+文件名模式保留最近 N 份，删除更旧的。

背景：清库备份、整库还原点、更新前代码备份都是"只增不减"的快照，
跑得越久堆得越多。本模块在每次生成新快照后调用，把旧快照裁剪到配置份数。

判定用 mtime 而非文件名时间戳：文件名可能手工改写或复制到别的机器，
mtime 是文件系统记录的真实生成顺序；同秒生成时再按文件名排序兜底。
"""
from pathlib import Path

import config


def prune(directory, prefix, suffix, keep=None):
    """保留 directory 下匹配 prefix*.suffix 的最近 keep 份文件。

    keep<=0 表示不裁剪（保留全部），用于关闭策略。
    返回被删除的文件名列表，调用方可写进操作结果/日志。
    """
    if keep is None:
        keep = config.BACKUP_KEEP_DEFAULT
    keep = int(keep)
    if keep <= 0:
        return []
    d = Path(directory)
    if not d.is_dir():
        return []
    files = [f for f in d.iterdir()
             if f.is_file() and f.name.startswith(prefix) and f.name.endswith(suffix)]
    if len(files) <= keep:
        return []
    # (mtime, name) 倒序：新的在前；同秒时文件名时间戳再分先后
    files.sort(key=lambda f: (f.stat().st_mtime, f.name), reverse=True)
    removed = []
    for f in files[keep:]:
        try:
            f.unlink()
            removed.append(f.name)
        except OSError:
            # 删除失败不能影响主流程（备份/还原已成功），留给下次清理
            pass
    return removed


def prune_all():
    """裁剪全部三类快照，供手动调用/启动时清理历史遗留。"""
    return {
        "backups": prune(config.DATA_DIR / "backups", "pin_inventory_backup_", ".sqlite3",
                         config.BACKUP_KEEP),
        "restore_points": prune(config.EXPORT_DIR, "restore_point_", ".sqlite3",
                                config.RESTORE_POINT_KEEP),
        "code_backups": prune(config.EXPORT_DIR, "code_backup_", ".zip",
                              config.CODE_BACKUP_KEEP),
    }

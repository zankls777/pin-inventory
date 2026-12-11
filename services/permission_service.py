# -*- coding: utf-8 -*-
"""页签级权限：角色 -> 可见页签，落库 role_permission，权限管理页可勾选修改。"""
from db import all_rows, now, transaction
import config


def ensure_seed(conn):
    """首次建库时按 config.ROLE_TABS_DEFAULT 播种；表里已有数据就不动，
    保证后续一切以人工在页面上勾选的结果为准。"""
    if conn.execute("SELECT COUNT(*) FROM role_permission").fetchone()[0]:
        return 0
    stamp = now()
    n = 0
    with transaction(conn):
        for role, tabs in config.ROLE_TABS_DEFAULT.items():
            for tab in tabs:
                conn.execute(
                    """INSERT OR IGNORE INTO role_permission(role,tab,updated_by,updated_at)
                       VALUES(?,?,'system',?)""", (role, tab, stamp))
                n += 1
    return n


def ensure_tab(conn, tab, roles):
    """升级时新增页签的补齐：仅当该页签从未出现在权限表里，才按默认矩阵放行对应角色。

    已有人工勾选结果一律不覆盖（包括管理员主动取消过某角色该页签的情形）。
    """
    if tab not in config.TAB_LABELS:
        raise ValueError("未知页签: " + str(tab))
    if conn.execute("SELECT COUNT(*) FROM role_permission WHERE tab = ?", (tab,)).fetchone()[0]:
        return 0
    stamp = now()
    n = 0
    with transaction(conn):
        for role in roles:
            if role in config.ROLES:
                conn.execute(
                    """INSERT OR IGNORE INTO role_permission(role,tab,updated_by,updated_at)
                       VALUES(?,?,'system',?)""", (role, tab, stamp))
                n += 1
    return n


def matrix(conn):
    """全角色矩阵：{role: [tab,...]}，缺失的按空列表补齐，前端铺表格不用判空。"""
    rows = all_rows(conn, "SELECT role, tab FROM role_permission ORDER BY role, tab")
    data = {role: [] for role in config.ROLES}
    for r in rows:
        if r["role"] in data and r["tab"] in config.TAB_LABELS:
            data[r["role"]].append(r["tab"])
    # 按页签定义顺序排列，页面勾选后不会来回跳
    order = {k: i for i, k in enumerate(config.TAB_KEYS)}
    for role in data:
        data[role].sort(key=lambda t: order.get(t, 999))
    return data


def tabs_for(conn, role):
    data = matrix(conn)
    return data.get(role) or []


def save_matrix(conn, incoming, operator=""):
    """整表覆盖保存。校验：
    - 角色必须是 admin/technician/qc；
    - 页签必须在 config.TAB_LABELS 里；
    - admin 的锁定页签（权限管理/驾驶舱）不允许被取消，否则会把自己锁死。
    """
    if not isinstance(incoming, dict) or not incoming:
        raise ValueError("缺少角色权限数据")
    clean = {}
    for role in config.ROLES:
        tabs = incoming.get(role)
        if tabs is None:
            tabs = []
        if not isinstance(tabs, list):
            raise ValueError(f"{role} 的页签必须是数组")
        normalized = []
        for t in tabs:
            t = str(t)
            if t not in config.TAB_LABELS:
                raise ValueError(f"未知页签: {t}")
            if t not in normalized:
                normalized.append(t)
        clean[role] = normalized
    for role, locked in config.ROLE_TABS_LOCKED.items():
        for tab in locked:
            if tab not in clean[role]:
                clean[role].append(tab)
    stamp = now()
    with transaction(conn):
        conn.execute("DELETE FROM role_permission")
        for role, tabs in clean.items():
            for tab in tabs:
                conn.execute(
                    """INSERT INTO role_permission(role,tab,updated_by,updated_at)
                       VALUES(?,?,?,?)""", (role, tab, operator, stamp))
    return matrix(conn)

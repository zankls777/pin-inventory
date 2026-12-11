"""API 公共工具：统一响应、分页、身份取值。"""
from flask import jsonify, request, session

import config
from services.labels import attach


def ok(data=None, **extra):
    # 响应里附 <key>_label 中文记录；原始枚举值保留，兼容既有筛选与二次处理
    attach(data)
    if data is None:
        return jsonify({"ok": True, **extra})
    if isinstance(data, dict):
        return jsonify({**data, **extra} if extra else data)
    return jsonify(data)


def fail(message, code=400, name="BAD_REQUEST"):
    return jsonify({"error": str(message), "name": name}), code


def payload():
    return request.get_json(silent=True) or {}


def paging():
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    try:
        size = int(request.args.get("size", config.DEFAULT_PAGE_SIZE))
    except ValueError:
        size = config.DEFAULT_PAGE_SIZE
    return page, min(max(size, 1), config.MAX_PAGE_SIZE)


def args_filter(*keys):
    return {k: request.args[k] for k in keys if request.args.get(k)}


def actor():
    return session.get("user", {}).get("name", "")


def actor_id():
    return session.get("user", {}).get("user_id")

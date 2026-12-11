"""模块F 接口：报表导出、自定义导出、数据备份、台账导入、备份回灌。"""
import io
import json
import tempfile
from pathlib import Path

from flask import Blueprint, g, request, send_file

from api.auth import login_required, write_required
from api.common import actor, ok, payload
from db import get_db
from services import db_backup_service, export_service, import_service

bp = Blueprint("exports", __name__)


def _download(data, filename, mime):
    return send_file(io.BytesIO(data), mimetype=mime, as_attachment=True, download_name=filename)


@bp.get("/api/export/entities")
@login_required
def entities():
    return ok({"entities": list(export_service.ENTITY_COLUMNS)})


@bp.get("/api/export/report")
@login_required
def export_report():
    from services import report_service
    report = report_service.build_report(
        get_db(), request.args.get("type", "inventory_monthly"),
        request.args.get("period", "month"), request.args.get("date") or None,
        int(request.args.get("top_n", 20)))
    fmt = request.args.get("format", "xlsx")
    if fmt not in ("xlsx", "csv"):
        raise ValueError("format 必须是 xlsx/csv")
    return _download(*export_service.report_bytes(report, fmt))


@bp.post("/api/export/query")
@login_required
def export_query():
    data = payload()
    fmt = data.get("format", "xlsx")
    if fmt not in ("xlsx", "csv"):
        raise ValueError("format 必须是 xlsx/csv")
    return _download(*export_service.query_export(get_db(), data.get("entity", "inventory"),
                                                  fmt, data.get("filters") or {}))


@bp.get("/api/export/backup")
@login_required
def export_backup():
    """默认直接下载 SQLite 数据库文件；json/sql 保留给旧版逐表备份。"""
    fmt = request.args.get("format", "db")
    start = request.args.get("from", "")
    end = request.args.get("to", "")
    if fmt in ("db", "sqlite3"):
        return _download(*db_backup_service.backup_bytes(get_db()))
    if fmt == "json":
        return _download(*export_service.backup_json(get_db(), start, end))
    if fmt == "sql":
        return _download(*export_service.backup_sql(get_db(), start, end))
    raise ValueError("format 必须是 db/json/sql")


@bp.post("/api/import/backup")
@write_required
def import_backup():
    """数据库文件 → 整库还原；JSON → merge/replace 逐表回灌（兼容旧备份）。"""
    fs = request.files.get("file")
    if not fs or not fs.filename:
        raise ValueError("缺少备份文件（字段名 file）")
    ext = Path(fs.filename).suffix.lower()
    if ext == ".json":
        mode = request.form.get("mode", "merge")
        if mode not in ("merge", "replace"):
            raise ValueError("mode 必须是 merge/replace")
        try:
            data = json.load(fs.stream)
        except Exception as exc:
            raise ValueError(f"备份文件不是合法 JSON: {exc}")
        return ok(export_service.restore_json(get_db(), data, mode, actor()))
    if ext in db_backup_service.DB_EXTS:
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
            fs.save(tmp.name)
            tmp_path = tmp.name
        try:
            # 关掉本请求持有的连接，避免整库覆盖时自己锁住目标库
            conn = g.pop("db", None)
            if conn is not None:
                conn.close()
            return ok(db_backup_service.restore(tmp_path, actor()))
        finally:
            Path(tmp_path).unlink(missing_ok=True)
    raise ValueError("备份文件必须是 .sqlite3/.sqlite/.db 数据库文件，或 .json 旧版备份")


@bp.post("/api/import/ledger")
@write_required
def import_ledger():
    fs = request.files.get("file")
    if not fs or not fs.filename:
        raise ValueError("缺少台账文件（字段名 file）")
    ext = Path(fs.filename).suffix.lower()
    if ext not in (".xlsx", ".xlsm", ".csv"):
        raise ValueError("台账文件必须是 .xlsx/.xlsm/.csv")
    with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
        fs.save(tmp.name)
        tmp_path = tmp.name
    try:
        result = import_service.import_ledger(get_db(), tmp_path,
                                              request.form.get("sheet") or None,
                                              request.form.get("initial_tx") == "1",
                                              actor())
    finally:
        Path(tmp_path).unlink(missing_ok=True)
    return ok(result)

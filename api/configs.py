"""针配置清单接口：车种 / HOLDER NO 下使用的 PIN 型号与数量。"""
import io
import tempfile
from pathlib import Path

from flask import Blueprint, request, send_file

from api.auth import login_required, write_required
from api.common import actor, args_filter, ok, paging, payload
from db import get_db
from services import config_import_service, config_service, export_service

bp = Blueprint("configs", __name__, url_prefix="/api/configs")

TEMPLATE_COLUMNS = [
    {"key": "car_model", "label": "车种", "width": 18},
    {"key": "holder_no", "label": "HOLDER NO", "width": 18},
    {"key": "pin_no", "label": "PIN NO", "width": 22},
    {"key": "quantity", "label": "使用数量", "width": 12},
    {"key": "remark", "label": "备注", "width": 28},
]
TEMPLATE_ROWS = [
    {"car_model": "车型A", "holder_no": "H-001", "pin_no": "（填写已建档的 PIN NO）", "quantity": 2, "remark": "示例行，导入前删除"},
    {"car_model": "车型A", "holder_no": "H-001", "pin_no": "（填写已建档的 PIN NO）", "quantity": 4, "remark": "示例行，导入前删除"},
]


@bp.get("")
@login_required
def list_configs():
    page, size = paging()
    f = args_filter("car_model", "holder_no", "pin_no", "keyword")
    return ok(config_service.list_configs(get_db(), f, page, size))


@bp.get("/options")
@login_required
def options():
    return ok(config_service.options(get_db()))


@bp.get("/template")
@login_required
def template():
    """批量导入模板：表头与解析器 ALIASES 一致，直接填完即可上传。"""
    data = export_service.make_xlsx("针配置清单导入模板", TEMPLATE_COLUMNS, TEMPLATE_ROWS,
                                   meta="填写说明：车种 / HOLDER NO / PIN NO / 使用数量 必填；PIN NO 需先在基础数据管理建档")
    return send_file(io.BytesIO(data), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     as_attachment=True, download_name="针配置清单导入模板.xlsx")


@bp.post("/import")
@write_required
def import_file():
    """Excel/CSV 批量导入针配置清单；逐行校验，失败行不影响其余行。"""
    fs = request.files.get("file")
    if not fs or not fs.filename:
        raise ValueError("缺少导入文件（字段名 file）")
    ext = Path(fs.filename).suffix.lower()
    if ext not in (".xlsx", ".xlsm", ".csv"):
        raise ValueError("导入文件必须是 .xlsx/.xlsm/.csv")
    with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
        fs.save(tmp.name)
        tmp_path = tmp.name
    try:
        rows, sheet, header_row, has_header = config_import_service.read_rows(
            tmp_path, request.form.get("sheet") or None)
        stats = config_import_service.import_configs(
            get_db(), rows, actor(), request.form.get("mode", "upsert"))
    finally:
        Path(tmp_path).unlink(missing_ok=True)
    stats.update({"file": fs.filename, "sheet": sheet, "header_row": header_row,
                  "has_header": has_header, "operator": actor()})
    return ok(stats)


@bp.post("")
@write_required
def save_one():
    """单条登记（也兼容 items 数组，走同一套 UPSERT 逻辑）。"""
    return ok(config_service.save_batch(get_db(), payload(), actor()), created=True)


@bp.post("/batch")
@write_required
def save_batch():
    """一个车种 + 一个 HOLDER NO 下批量登记多个 PIN 型号及数量。"""
    return ok(config_service.save_batch(get_db(), payload(), actor()), created=True)


@bp.put("/<int:config_id>")
@write_required
def update_config(config_id):
    return ok({"item": config_service.update_config(get_db(), config_id, payload(), actor())})


@bp.delete("/<int:config_id>")
@write_required
def delete_config(config_id):
    return ok(config_service.delete_config(get_db(), config_id))


@bp.delete("/group")
@write_required
def delete_group():
    car_model = str(request.args.get("car_model") or "").strip()
    holder_no = str(request.args.get("holder_no") or "").strip()
    if not car_model or not holder_no:
        raise ValueError("car_model 与 holder_no 必填")
    return ok(config_service.delete_group(get_db(), car_model, holder_no))

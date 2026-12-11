"""模块F 接口：附件上传 / 查询 / 下载。"""
from flask import Blueprint, request, send_file

from api.auth import login_required, write_required
from api.common import actor, fail, ok
from db import get_db
from services import attachment_service

bp = Blueprint("attachments", __name__, url_prefix="/api/attachments")


@bp.post("/upload")
@write_required
def upload():
    row = attachment_service.save(get_db(), request.files.get("file"),
                                  request.form.get("related_type", "ORDER"),
                                  request.form.get("related_id", ""), actor())
    return ok({"item": row}, created=True)


@bp.get("")
@login_required
def list_files():
    return ok({"items": attachment_service.list_files(get_db(),
                                                       request.args.get("related_type", ""),
                                                       request.args.get("related_id", ""))})


@bp.get("/<int:file_id>/download")
@login_required
def download(file_id):
    found = attachment_service.get_file(get_db(), file_id)
    if not found:
        return fail("附件不存在或文件已丢失", 404, "NOT_FOUND")
    row, path = found
    return send_file(str(path), mimetype=row["mime"],
                     as_attachment=request.args.get("inline") != "1",
                     download_name=row["original_name"])

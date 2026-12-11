"""模块F：工单 / PIN 型号 / 封条记录的附件上传、查看与下载。"""
import mimetypes
import re
import uuid
from pathlib import Path

import config
from db import now, all_rows, one_row, transaction


def _safe_name(name):
    base = Path(str(name or "file")).name
    return re.sub(r'[\\/:*?"<>|\r\n]', "_", base)[:180] or "file"


def save(conn, fs, related_type, related_id, uploader=""):
    if related_type not in ("ORDER", "PIN", "SEAL"):
        raise ValueError("related_type 必须是 ORDER/PIN/SEAL")
    if not fs or not getattr(fs, "filename", ""):
        raise ValueError("缺少上传文件")
    original = _safe_name(fs.filename)
    ext = Path(original).suffix.lower()
    if ext not in config.ALLOWED_EXTENSIONS:
        raise ValueError("不允许的文件类型: " + ext)
    config.ensure_dirs()
    stored = f"{uuid.uuid4().hex}{ext}"
    dest = config.UPLOAD_DIR / stored
    fs.save(str(dest))
    size = dest.stat().st_size
    if size > config.MAX_UPLOAD_MB * 1024 * 1024:
        dest.unlink(missing_ok=True)
        raise ValueError(f"文件超过 {config.MAX_UPLOAD_MB} MB 限制")
    mime = mimetypes.guess_type(original)[0] or "application/octet-stream"
    with transaction(conn):
        cur = conn.execute("""INSERT INTO attachment(related_type,related_id,original_name,stored_name,
                              rel_path,mime,size,uploader,uploaded_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                           (related_type, str(related_id), original, stored, stored, mime, size, uploader, now()))
    return one_row(conn, "SELECT * FROM attachment WHERE file_id = ?", (cur.lastrowid,))


def list_files(conn, related_type="", related_id=""):
    where = ["1=1"]
    args = []
    if related_type:
        where.append("related_type = ?")
        args.append(related_type)
    if related_id:
        where.append("related_id = ?")
        args.append(str(related_id))
    return all_rows(conn, "SELECT * FROM attachment WHERE " + " AND ".join(where) +
                    " ORDER BY file_id DESC", args)


def get_file(conn, file_id):
    row = one_row(conn, "SELECT * FROM attachment WHERE file_id = ?", (file_id,))
    if not row:
        return None
    path = config.UPLOAD_DIR / row["rel_path"]
    if not path.is_file():
        return None
    return row, path

"""全局配置：所有可变参数走环境变量，代码里不写死业务数值。"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("PIN_DATA_DIR", str(ROOT / "data"))).resolve()
DB_PATH = Path(os.environ.get("PIN_DB_PATH", str(DATA_DIR / "pin_inventory.sqlite3"))).resolve()
UPLOAD_DIR = Path(os.environ.get("PIN_UPLOAD_DIR", str(DATA_DIR / "uploads"))).resolve()
EXPORT_DIR = Path(os.environ.get("PIN_EXPORT_DIR", str(DATA_DIR / "exports"))).resolve()
OUTBOX_PATH = Path(os.environ.get("PIN_OUTBOX", str(DATA_DIR / "outbox.jsonl"))).resolve()
SCHEMA_PATH = ROOT / "schema.sql"

SECRET_KEY = os.environ.get("PIN_SECRET_KEY", "pin-inventory-dev-secret-change-me")
HOST = os.environ.get("PIN_HOST", "127.0.0.1")
PORT = int(os.environ.get("PIN_PORT", "5800"))
DEBUG = os.environ.get("PIN_DEBUG", "0") == "1"

# 生产模式：serve.py 启动时置 PIN_PROD=1，仅此模式启用安全头、请求 ID 与结构化日志
PROD = os.environ.get("PIN_PROD", "0") == "1"
PROD_HOST = os.environ.get("PIN_PROD_HOST", "127.0.0.1")
PROD_PORT = int(os.environ.get("PIN_PROD_PORT", "5800"))
PROD_THREADS = int(os.environ.get("PIN_PROD_THREADS", "8"))
PROD_CONNECTION_LIMIT = int(os.environ.get("PIN_PROD_CONNECTION_LIMIT", "100"))
PROD_CHANNEL_TIMEOUT = int(os.environ.get("PIN_PROD_CHANNEL_TIMEOUT", "120"))
# 前置反向代理时填代理 IP，waitress 才信任 X-Forwarded-* 取真实客户端 IP
PROD_TRUSTED_PROXY = os.environ.get("PIN_PROD_TRUSTED_PROXY", "").strip()
# 反向代理终结 HTTPS 后置 1；直连 HTTP 置 1 会导致会话 Cookie 不下发
COOKIE_SECURE = os.environ.get("PIN_COOKIE_SECURE", "0") == "1"

# 关于页 / GitHub 更新：默认值可在关于页覆盖（落 app_settings 表）
APP_NAME = "PIN 针库存管理系统"
APP_VERSION = os.environ.get("PIN_APP_VERSION", "1.0.0")
REPO_URL = os.environ.get("PIN_REPO_URL", "https://github.com/z91772524-ai/pojia-next/")
REPO_BRANCH = os.environ.get("PIN_REPO_BRANCH", "main")
# 私有仓库 / API 限流时需要令牌；留空则回退到 git credential helper 里已有的 github.com 凭据
GITHUB_TOKEN = os.environ.get("PIN_GITHUB_TOKEN", "").strip()

# 会话与分页
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
PERMANENT_SESSION_LIFETIME = int(os.environ.get("PIN_SESSION_LIFETIME", "28800"))
DEFAULT_PAGE_SIZE = int(os.environ.get("PIN_PAGE_SIZE", "50"))
MAX_PAGE_SIZE = int(os.environ.get("PIN_MAX_PAGE_SIZE", "1000"))

# 预警与采购建议：建议量 = (安全库存 - 现在库) * 系数，向上取整
SUGGEST_MULTIPLIER = float(os.environ.get("PIN_SUGGEST_MULTIPLIER", "1.5"))
SUGGEST_MIN_QTY = int(os.environ.get("PIN_SUGGEST_MIN_QTY", "1"))

# 通知：默认落地到本地 outbox（可验证、可回放）；配置 SMTP 后走真实邮件
MAIL_ENABLED = os.environ.get("PIN_MAIL_ENABLED", "0") == "1"
MAIL_HOST = os.environ.get("PIN_MAIL_HOST", "")
MAIL_PORT = int(os.environ.get("PIN_MAIL_PORT", "25"))
MAIL_USER = os.environ.get("PIN_MAIL_USER", "")
MAIL_PASSWORD = os.environ.get("PIN_MAIL_PASSWORD", "")
MAIL_FROM = os.environ.get("PIN_MAIL_FROM", "pin-inventory@localhost")
MAIL_TO = [x.strip() for x in os.environ.get("PIN_MAIL_TO", "").split(",") if x.strip()]
MAIL_USE_TLS = os.environ.get("PIN_MAIL_USE_TLS", "0") == "1"
MAIL_USE_SSL = os.environ.get("PIN_MAIL_USE_SSL", "0") == "1"
MAIL_TIMEOUT = int(os.environ.get("PIN_MAIL_TIMEOUT", "10"))

# 上传附件
MAX_UPLOAD_MB = int(os.environ.get("PIN_MAX_UPLOAD_MB", "20"))
# 整库备份文件可能远大于单个附件，单独给备份上传/还原留额度
MAX_BACKUP_MB = int(os.environ.get("PIN_MAX_BACKUP_MB", "200"))
MAX_BODY_MB = max(MAX_UPLOAD_MB, MAX_BACKUP_MB)

# 备份文件保留份数：清库前快照 / 整库还原点 / 更新前代码备份
# 设为 0 表示不裁剪（全部保留）；三类独立配置，按最近修改时间保留最新的 N 份。
BACKUP_KEEP_DEFAULT = 5
BACKUP_KEEP = int(os.environ.get("PIN_BACKUP_KEEP", str(BACKUP_KEEP_DEFAULT)))
RESTORE_POINT_KEEP = int(os.environ.get("PIN_RESTORE_POINT_KEEP", "3"))
CODE_BACKUP_KEEP = int(os.environ.get("PIN_CODE_BACKUP_KEEP", "3"))
ALLOWED_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp",
    ".pdf", ".txt", ".csv", ".xlsx", ".xls", ".doc", ".docx", ".zip",
}

ROLES = ("admin", "technician", "qc")
ROLE_LABELS = {"admin": "管理员", "technician": "技术员", "qc": "QC"}
PERSONNEL_ROLES = ("TECH", "QC", "GROUP")
ORDER_STATUS = ("PENDING", "DONE", "CANCELLED")
CHANGE_TYPES = ("IN", "OUT", "ADJUST")

# 页签清单（前端 data-tab 与中文名一一对应），权限管理页按它铺矩阵
TAB_LABELS = {
    "dashboard": "数据驾驶舱",
    "board": "库存看板",
    "pins": "基础数据管理",
    "master": "主数据维护",
    "configs": "针配置清单",
    "transactions": "出入库流水",
    "orders": "更换工单",
    "history": "历史追溯",
    "seals": "封条管理",
    "reports": "报表中心",
    "exports": "导出与备份",
    "attachments": "附件资料",
    "logs": "日志管理",
    "permissions": "权限管理",
    "about": "关于与更新",
}
TAB_KEYS = tuple(TAB_LABELS.keys())
# 首次初始化 role_permission 的种子值；之后一律以库里的配置为准
ROLE_TABS_DEFAULT = {
    "admin": ["dashboard", "board", "pins", "master", "configs", "transactions", "orders", "history",
              "seals", "reports", "exports", "attachments", "logs", "permissions", "about"],
    "technician": ["dashboard", "board", "pins", "configs", "transactions", "orders", "history",
                   "seals", "reports", "attachments"],
    "qc": ["dashboard", "board", "orders", "history", "seals", "reports", "attachments"],
}
# 管理员必须始终可见的页签：留一个口子，防止把自己锁在权限页外面
ROLE_TABS_LOCKED = {"admin": ("permissions", "dashboard")}

# 主数据字典：类型 -> 中文名。表单里这些字段既可选已有值，也可手录新值。
MASTER_TYPES = {
    "HOLDER_NO": "HOLDER NO",
    "BOX_NAME": "盒子名",
    "CAR_MODEL": "车种",
    "TEAM_GROUP": "组别",
    "REASON": "更换原因",
}
# 工单表上的字段名 -> 对应主数据类型（新值自动登记时用）
ORDER_MASTER_FIELDS = {
    "holder_no": "HOLDER_NO",
    "box_name": "BOX_NAME",
    "car_model": "CAR_MODEL",
    "team_group": "TEAM_GROUP",
    "reason": "REASON",
}


def ensure_dirs():
    for p in (DATA_DIR, UPLOAD_DIR, EXPORT_DIR, DB_PATH.parent, OUTBOX_PATH.parent):
        p.mkdir(parents=True, exist_ok=True)

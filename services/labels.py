"""展示层中文记录映射。

数据库 CHECK 约束、SQL/JSON 原始备份仍保留英文枚举（可回灌、可与旧数据互换）；
页面徽章、下拉项、Excel/CSV 报表、通知文本统一按本表写中文记录。
"""
from typing import Any

# 键为数据库里的原始枚举值；精确匹配优先，其次大写匹配（兼容大小写混用）
LABELS = {
    # 库存/预警状态
    "OK": "正常", "LOW": "低库存", "CRITICAL": "严重不足", "RECOVERED": "已恢复",
    # 工单 / 采购申请状态
    "PENDING": "待处理", "DONE": "已完成", "CANCELLED": "已取消",
    "OPEN": "未关闭", "CLOSED": "已关闭",
    # 出入库 / 封条流水类型
    "IN": "入库", "OUT": "出库", "ADJUST": "盘点调整",
    # 历史追溯记录类型 / 附件关联对象
    "ORDER": "更换工单", "TX": "库存流水", "SEAL": "封条记录", "PIN": "PIN型号",
    # 来源 / 通知通道 / 发送状态
    "AUTO": "自动生成", "MANUAL": "手工录入", "ALERT": "预警生成",
    "LOG": "系统日志", "SMTP": "邮件", "OUTBOX": "消息通道",
    "SENT": "已发送", "FALLBACK": "降级发送",
    # 人员类别 / 系统角色（小写为 role 字段，大写为 role_type 字段）
    "TECH": "技术Team", "QC": "QC担当", "GROUP": "生产组别",
    "admin": "管理员", "technician": "技术员", "qc": "QC",
    # 操作日志方法 / 模块
    "POST": "新增", "PUT": "修改", "DELETE": "删除", "PATCH": "修改",
    "auth": "登录认证", "pins": "PIN型号库", "personnel": "人员管理", "inventory": "库存管理",
    "orders": "更换工单", "seals": "封条管理", "reports": "报表中心", "export": "导出与备份",
    "import": "数据导入", "attachments": "附件资料", "logs": "操作日志",
    "update": "系统更新", "about": "关于与更新",
    # 导出实体名
    "pins": "PIN型号库", "inventory": "库存看板", "transactions": "库存流水",
    "orders": "更换工单", "history": "历史追溯", "seals": "封条记录",
    "purchase": "采购申请", "alerts": "预警日志", "personnel": "人员与组别",
    "logs": "操作日志", "master": "主数据维护", "configs": "针配置清单",
}

# 这些列的值属于枚举，进入 Excel/CSV 时改写为中文记录
TRANSLATED_KEYS = frozenset({
    "status", "level", "alert_level", "change_type", "record_type",
    "source", "role", "role_type", "channel", "related_type",
    "method", "module",
})

# 这些列在 JSON 响应里附加 <key>_label，原枚举值保留，前端与二次处理都可用
LABEL_KEYS = frozenset(TRANSLATED_KEYS | {"active"})


def label(value: Any) -> str:
    """单个枚举值转中文；未在表内的值原样返回，不吞掉业务数据。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    s = str(value)
    if s in LABELS:
        return LABELS[s]
    return LABELS.get(s.upper(), s)


def display_value(key: str, value: Any) -> Any:
    """导出单元格取值：仅枚举列改写，数值/日期/文本保持原样。"""
    if key == "active" and isinstance(value, int) and not isinstance(value, bool):
        return "启用" if value else "停用"
    if key in TRANSLATED_KEYS and isinstance(value, str):
        return label(value)
    return value


def attach(obj: Any) -> Any:
    """原地为 dict 递归挂 <key>_label。接口返回值用；不改动原始枚举字段。"""
    if isinstance(obj, dict):
        for key in LABEL_KEYS:
            if key not in obj:
                continue
            raw = obj[key]
            if isinstance(raw, (str, int)) and not isinstance(raw, bool):
                text = ("启用" if raw else "停用") if key == "active" else label(raw)
                obj.setdefault(key + "_label", text)
        for value in obj.values():
            attach(value)
    elif isinstance(obj, (list, tuple)):
        for value in obj:
            attach(value)
    return obj

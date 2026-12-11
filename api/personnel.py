"""模块A 接口：人员/组别/用户，以及前端下拉选项。"""
from flask import Blueprint, request

from api.auth import admin_required, login_required, write_required
from api.common import actor_id, ok, paging, payload
from db import all_rows, get_db
from services import master_service, personnel_service, report_service
import config

bp = Blueprint("personnel", __name__, url_prefix="/api")


@bp.get("/personnel")
@login_required
def list_personnel():
    page, size = paging()
    return ok(personnel_service.list_personnel(get_db(), request.args.get("role_type", ""),
                                               request.args.get("team_group", ""),
                                               request.args.get("all") != "1", page, size))


@bp.post("/personnel")
@write_required
def create_personnel():
    return ok({"item": personnel_service.create_personnel(get_db(), payload())}, created=True)


@bp.put("/personnel/<int:person_id>")
@write_required
def update_personnel(person_id):
    return ok({"item": personnel_service.update_personnel(get_db(), person_id, payload())})


@bp.delete("/personnel/<int:person_id>")
@write_required
def delete_personnel(person_id):
    # ?hard=1 物理删除，默认只停用（历史单据里的姓名文本不受影响）
    hard = request.args.get("hard") == "1"
    return ok(personnel_service.delete_personnel(get_db(), person_id, hard=hard))


@bp.get("/users")
@admin_required
def list_users():
    page, size = paging()
    return ok(personnel_service.list_users(get_db(), page, size))


@bp.post("/users")
@admin_required
def create_user():
    return ok({"item": personnel_service.create_user(get_db(), payload())}, created=True)


@bp.put("/users/<int:user_id>")
@admin_required
def update_user(user_id):
    return ok({"item": personnel_service.update_user(get_db(), user_id, payload())})


@bp.delete("/users/<int:user_id>")
@admin_required
def delete_user(user_id):
    # 传 requester_id 供服务层拦住「删自己 / 删最后一个管理员」
    return ok(personnel_service.delete_user(get_db(), user_id, requester_id=actor_id()))


@bp.get("/meta/options")
@login_required
def options():
    conn = get_db()
    people = personnel_service.list_personnel(conn, size=config.MAX_PAGE_SIZE)["items"]
    master = master_service.options_map(conn)
    # 组别唯一数据源：人员与组别页里 role_type='GROUP' 的记录（组立1 / 组立2 …）。
    # 老库还没建组别档案时才退回维护字典里的历史值，避免升级后下拉空白。
    groups = [p["name"] for p in people if p["role_type"] == "GROUP"]
    if not groups:
        groups = master.get("TEAM_GROUP", [])
    # 同时返回 value 与 pin_no，前端下拉、批次明细行都可直接取值
    pins = all_rows(conn, "SELECT pin_no AS value, pin_no, spec FROM pin_base_info WHERE is_deleted=0 ORDER BY pin_no")
    return ok({
        "groups": groups,
        "car_models": master.get("CAR_MODEL", []),
        "holders": master.get("HOLDER_NO", []),
        "boxes": master.get("BOX_NAME", []),
        "reasons": master.get("REASON", []),
        # 按类型分组的原始字典，供录入表单判断「是否新值」
        "master": master,
        "master_types": master_service.type_list(),
        "tech_owners": [p["name"] for p in people if p["role_type"] == "TECH"],
        "qc_owners": [p["name"] for p in people if p["role_type"] == "QC"],
        "pins": pins, "roles": list(config.ROLES), "order_status": list(config.ORDER_STATUS),
        "change_types": list(config.CHANGE_TYPES),
        "report_types": report_service.REPORT_TYPES, "periods": report_service.PERIODS,
        "export_entities": ["pins", "inventory", "transactions", "orders", "history",
                            "seals", "purchase", "alerts", "personnel", "configs"],
    })

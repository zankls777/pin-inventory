-- PIN 针库存 / 更换工单 / 封条管理系统
-- 所有时间字段为本地时间字符串 YYYY-MM-DD HH:MM:SS，日期字段为 YYYY-MM-DD。

CREATE TABLE IF NOT EXISTS pin_base_info (
    pin_no        TEXT PRIMARY KEY,
    spec          TEXT NOT NULL DEFAULT '',
    safety_stock  INTEGER NOT NULL DEFAULT 0 CHECK (safety_stock >= 0),
    supplier      TEXT NOT NULL DEFAULT '',
    unit          TEXT NOT NULL DEFAULT 'PCS',
    category      TEXT NOT NULL DEFAULT '',
    holder_no     TEXT NOT NULL DEFAULT '',
    remark        TEXT NOT NULL DEFAULT '',
    is_deleted    INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pin_inventory (
    pin_no          TEXT PRIMARY KEY REFERENCES pin_base_info(pin_no) ON DELETE CASCADE,
    prev_month_qty  INTEGER NOT NULL DEFAULT 0,
    -- 盘点可能把账实差异调成负数（账面短少），因此不加 >= 0 约束；
    -- 正常入库/出库仍由服务层与流水约束保证不会扣成负数。
    current_qty     INTEGER NOT NULL DEFAULT 0,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS inventory_transaction (
    tx_id             INTEGER PRIMARY KEY AUTOINCREMENT,
    pin_no            TEXT NOT NULL REFERENCES pin_base_info(pin_no),
    change_type       TEXT NOT NULL CHECK (change_type IN ('IN','OUT','ADJUST')),
    -- ADJUST 表示盘点把库存直接设为 quantity（允许 0 与负数），IN/OUT 时 quantity 必须 > 0
    quantity          INTEGER NOT NULL CHECK (change_type = 'ADJUST' OR quantity > 0),
    related_order_id  INTEGER,
    operator          TEXT NOT NULL DEFAULT '',
    operator_id       INTEGER,
    tx_time           TEXT NOT NULL,
    tx_date           TEXT NOT NULL,
    note              TEXT NOT NULL DEFAULT '',
    balance_after     INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tx_pin_date ON inventory_transaction(pin_no, tx_date);
CREATE INDEX IF NOT EXISTS idx_tx_order ON inventory_transaction(related_order_id);

CREATE TABLE IF NOT EXISTS inventory_month_snapshot (
    pin_no          TEXT NOT NULL REFERENCES pin_base_info(pin_no),
    ym              TEXT NOT NULL,
    prev_month_qty  INTEGER NOT NULL DEFAULT 0,
    current_qty     INTEGER NOT NULL DEFAULT 0,
    in_qty          INTEGER NOT NULL DEFAULT 0,
    out_qty         INTEGER NOT NULL DEFAULT 0,
    apply_qty       INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    PRIMARY KEY (pin_no, ym)
);

CREATE TABLE IF NOT EXISTS purchase_request (
    request_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    pin_no          TEXT NOT NULL REFERENCES pin_base_info(pin_no),
    request_date    TEXT NOT NULL,
    qty             INTEGER NOT NULL CHECK (qty > 0),
    source          TEXT NOT NULL DEFAULT 'ALERT' CHECK (source IN ('ALERT','MANUAL')),
    status          TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN','CLOSED','CANCELLED')),
    operator        TEXT NOT NULL DEFAULT '',
    note            TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pr_pin_date ON purchase_request(pin_no, request_date);

CREATE TABLE IF NOT EXISTS pin_replacement_order (
    order_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no        TEXT NOT NULL UNIQUE,
    -- 同一 HOLDER NO 一次开盒可换多个 PIN NO：工单按 PIN 分行，共用 batch_no，整批只用 1 张封条
    batch_no        TEXT NOT NULL DEFAULT '',
    order_date      TEXT NOT NULL,
    team_group      TEXT NOT NULL DEFAULT '',
    car_model       TEXT NOT NULL DEFAULT '',
    holder_no       TEXT NOT NULL DEFAULT '',
    box_name        TEXT NOT NULL DEFAULT '',
    pin_no          TEXT NOT NULL REFERENCES pin_base_info(pin_no),
    -- 每个 PIN 针的实物编号（区别于型号 pin_no），由工单明细行录入
    pin_needle_no   TEXT NOT NULL DEFAULT '',
    quantity        INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
    reason          TEXT NOT NULL DEFAULT '',
    tech_owner      TEXT NOT NULL DEFAULT '',
    qc_owner        TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','DONE','CANCELLED')),
    remark          TEXT NOT NULL DEFAULT '',
    created_by      TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    finished_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_order_date ON pin_replacement_order(order_date);
CREATE INDEX IF NOT EXISTS idx_order_pin ON pin_replacement_order(pin_no);
CREATE INDEX IF NOT EXISTS idx_order_holder ON pin_replacement_order(holder_no);

CREATE TABLE IF NOT EXISTS seal_usage_record (
    record_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    related_order_id  INTEGER REFERENCES pin_replacement_order(order_id),
    use_date          TEXT NOT NULL,
    team_group        TEXT NOT NULL DEFAULT '',
    car_model         TEXT NOT NULL DEFAULT '',
    holder_no         TEXT NOT NULL DEFAULT '',
    box_name          TEXT NOT NULL DEFAULT '',
    reason            TEXT NOT NULL DEFAULT '',
    tech_owner        TEXT NOT NULL DEFAULT '',
    qc_owner          TEXT NOT NULL DEFAULT '',
    seal_qty          INTEGER NOT NULL DEFAULT 1 CHECK (seal_qty > 0),
    source            TEXT NOT NULL DEFAULT 'AUTO' CHECK (source IN ('AUTO','MANUAL')),
    operator          TEXT NOT NULL DEFAULT '',
    created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_seal_date ON seal_usage_record(use_date);
CREATE INDEX IF NOT EXISTS idx_seal_order ON seal_usage_record(related_order_id);

CREATE TABLE IF NOT EXISTS seal_stock (
    id             INTEGER PRIMARY KEY CHECK (id = 1),
    current_qty    INTEGER NOT NULL DEFAULT 0 CHECK (current_qty >= 0),
    safety_stock   INTEGER NOT NULL DEFAULT 0,
    updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS seal_transaction (
    tx_id             INTEGER PRIMARY KEY AUTOINCREMENT,
    change_type       TEXT NOT NULL CHECK (change_type IN ('IN','OUT','ADJUST')),
    -- ADJUST 表示盘点把封条库存直接设为 quantity
    quantity          INTEGER NOT NULL CHECK (quantity >= 0),
    related_order_id  INTEGER,
    operator          TEXT NOT NULL DEFAULT '',
    tx_time           TEXT NOT NULL,
    tx_date           TEXT NOT NULL,
    note              TEXT NOT NULL DEFAULT '',
    balance_after     INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS personnel (
    person_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    role_type    TEXT NOT NULL CHECK (role_type IN ('TECH','QC','GROUP')),
    team_group   TEXT NOT NULL DEFAULT '',
    active       INTEGER NOT NULL DEFAULT 1,
    created_at   TEXT NOT NULL,
    UNIQUE (name, role_type, team_group)
);

CREATE TABLE IF NOT EXISTS system_user (
    user_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    name          TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'technician' CHECK (role IN ('admin','technician','qc')),
    team_group    TEXT NOT NULL DEFAULT '',
    email         TEXT NOT NULL DEFAULT '',
    phone         TEXT NOT NULL DEFAULT '',
    active        INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alert_log (
    alert_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    pin_no        TEXT NOT NULL,
    current_qty   INTEGER NOT NULL,
    safety_stock  INTEGER NOT NULL,
    level         TEXT NOT NULL CHECK (level IN ('LOW','CRITICAL','RECOVERED')),
    channel       TEXT NOT NULL DEFAULT 'LOG',
    target        TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'SENT',
    message       TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_alert_pin_time ON alert_log(pin_no, created_at);

CREATE TABLE IF NOT EXISTS attachment (
    file_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    related_type  TEXT NOT NULL CHECK (related_type IN ('ORDER','PIN','SEAL')),
    related_id    TEXT NOT NULL,
    original_name TEXT NOT NULL,
    stored_name   TEXT NOT NULL,
    rel_path      TEXT NOT NULL,
    mime          TEXT NOT NULL DEFAULT '',
    size          INTEGER NOT NULL DEFAULT 0,
    uploader      TEXT NOT NULL DEFAULT '',
    uploaded_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_att_related ON attachment(related_type, related_id);

-- 操作日志：所有写操作（POST/PUT/DELETE）由 app.py 的 after_request 钩子自动记录
CREATE TABLE IF NOT EXISTS operation_log (
    log_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    operator     TEXT NOT NULL DEFAULT '',
    operator_id  INTEGER,
    method       TEXT NOT NULL DEFAULT '',
    module       TEXT NOT NULL DEFAULT '',
    path         TEXT NOT NULL DEFAULT '',
    target       TEXT NOT NULL DEFAULT '',
    detail       TEXT NOT NULL DEFAULT '',
    status_code  INTEGER NOT NULL DEFAULT 0,
    ip           TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_oplog_time ON operation_log(created_at);
CREATE INDEX IF NOT EXISTS idx_oplog_module ON operation_log(module, created_at);
CREATE INDEX IF NOT EXISTS idx_oplog_operator ON operation_log(operator, created_at);

-- 主数据维护：HOLDER NO / 盒子名 / 车种 / 组别 / 更换原因 的受控字典。
-- 页面上可直接选已有值，也可手录新值；新值先以 PENDING 落库，经二次确认后转 ACTIVE。
CREATE TABLE IF NOT EXISTS master_data (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    dict_type     TEXT NOT NULL CHECK (dict_type IN ('HOLDER_NO','BOX_NAME','CAR_MODEL','TEAM_GROUP','REASON')),
    dict_value    TEXT NOT NULL,
    remark        TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','PENDING','ARCHIVED')),
    source        TEXT NOT NULL DEFAULT 'MANUAL' CHECK (source IN ('MANUAL','HISTORY','FORM','IMPORT')),
    usage_count   INTEGER NOT NULL DEFAULT 0,
    created_by    TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    confirmed_by  TEXT NOT NULL DEFAULT '',
    confirmed_at  TEXT,
    UNIQUE (dict_type, dict_value)
);
CREATE INDEX IF NOT EXISTS idx_master_type ON master_data(dict_type, status, dict_value);

-- 页签级权限：角色 -> 可见页签。由「权限管理」页维护，登录后按角色下发到前端。
-- 只存「有权限」的行，没行=不可见，避免删除角色时残留脏数据。
CREATE TABLE IF NOT EXISTS role_permission (
    role        TEXT NOT NULL,
    tab         TEXT NOT NULL,
    updated_by  TEXT NOT NULL DEFAULT '',
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (role, tab)
);

-- 针配置清单：某个车种下，每个 HOLDER NO 分别使用哪些 PIN 型号、各用多少。
-- 一个 (car_model, holder_no, pin_no) 组合唯一；重复登记按数量覆盖（UPSERT）。
CREATE TABLE IF NOT EXISTS holder_pin_config (
    config_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    car_model    TEXT NOT NULL DEFAULT '',
    holder_no    TEXT NOT NULL DEFAULT '',
    pin_no       TEXT NOT NULL DEFAULT '',
    quantity     INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
    remark       TEXT NOT NULL DEFAULT '',
    created_by   TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    UNIQUE (car_model, holder_no, pin_no)
);
CREATE INDEX IF NOT EXISTS idx_config_group ON holder_pin_config(car_model, holder_no);
CREATE INDEX IF NOT EXISTS idx_config_pin ON holder_pin_config(pin_no);

-- 系统设置与更新状态：关于页面维护的代理/加速/仓库参数、本地版本与最后检查结果。
-- key-value 单表，随整库备份一起导出/还原（配置类，无按日期裁剪）。
CREATE TABLE IF NOT EXISTS app_settings (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL DEFAULT '',
    updated_by  TEXT NOT NULL DEFAULT '',
    updated_at  TEXT NOT NULL
);

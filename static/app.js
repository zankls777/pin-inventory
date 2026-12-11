/* PIN 针库存管理系统 - 原生 JS 单页前端，无外部 CDN 依赖 */
(() => {
  'use strict';

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const esc = (v) => String(v === null || v === undefined ? '' : v)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  const today = () => new Date().toISOString().slice(0, 10);
  const fmt = (v) => {
    if (v === null || v === undefined) return '';
    if (typeof v === 'boolean') return v ? '是' : '否';
    return String(v);
  };
  const qs = (obj) => {
    const p = new URLSearchParams();
    Object.entries(obj || {}).forEach(([k, v]) => {
      if (v !== '' && v !== undefined && v !== null && v !== false) p.set(k, String(v));
    });
    return p.toString();
  };

  const state = {
    user: null, options: {}, roleTabs: null, tab: 'dashboard',
    filters: {}, page: 1, size: 30,
    dashPeriod: 'month', dashDate: '', reportType: 'inventory_monthly', reportPeriod: 'month',
    lastConfigImport: null,
  };

  /* ---------------- 权限：账号决定可见窗口 ----------------
     admin 全量；technician 无日志/导出备份/主数据维护；qc 只读，看不到维护类页签。
     表内操作按钮与页面上的新增/导入按钮对 qc 统一隐藏（后端 write_required 同样拦住）。 */
  // 兜底矩阵：接口取不到时用它，正常以 role_permission 表（权限管理页）为准
  const ROLE_TABS = {
    admin: ['dashboard', 'board', 'pins', 'master', 'configs', 'transactions', 'orders', 'history',
      'seals', 'reports', 'exports', 'attachments', 'logs', 'permissions', 'about'],
    technician: ['dashboard', 'board', 'pins', 'configs', 'transactions', 'orders', 'history',
      'seals', 'reports', 'attachments'],
    qc: ['dashboard', 'board', 'orders', 'history', 'seals', 'reports', 'attachments'],
  };
  const roleOf = () => (state.user ? String(state.user.role || '') : '');
  const canWrite = () => roleOf() === 'admin' || roleOf() === 'technician';
  const isAdmin = () => roleOf() === 'admin';
  // 登录后由 /api/permissions/me 下发；未拿到时用兜底矩阵
  const allowedTabs = () => (Array.isArray(state.roleTabs) && state.roleTabs.length
    ? state.roleTabs : (ROLE_TABS[roleOf()] || ROLE_TABS.qc));
  const canOpen = (tab) => allowedTabs().includes(tab);

  /* ---------------- 中文记录 ----------------
     接口保留英文枚举（用于筛选/状态机），界面与下拉统一显示中文记录。 */
  const LABELS = {
    OK: '正常', LOW: '低库存', CRITICAL: '严重不足', RECOVERED: '已恢复',
    PENDING: '待处理', DONE: '已完成', CANCELLED: '已取消', OPEN: '未关闭', CLOSED: '已关闭',
    IN: '入库', OUT: '出库', ADJUST: '盘点调整',
    ORDER: '更换工单', TX: '库存流水', SEAL: '封条记录', PIN: 'PIN型号',
    AUTO: '自动生成', MANUAL: '手工录入', ALERT: '预警生成',
    LOG: '系统日志', SMTP: '邮件', OUTBOX: '消息通道', SENT: '已发送', FALLBACK: '降级发送',
    TECH: '技术Team', QC: 'QC担当', GROUP: '生产组别',
    admin: '管理员', technician: '技术员', qc: 'QC',
    pins: 'PIN型号库', inventory: '库存看板', transactions: '库存流水',
    orders: '更换工单', history: '历史追溯', seals: '封条记录',
    purchase: '采购申请', alerts: '预警日志', personnel: '人员与组别',
    logs: '操作日志',
    // 操作日志方法 / 模块
    POST: '新增', PUT: '修改', DELETE: '删除', PATCH: '修改',
    auth: '登录认证', pins: 'PIN型号库', personnel: '人员管理', inventory: '库存管理',
    orders: '更换工单', seals: '封条管理', reports: '报表中心', export: '导出与备份',
    import: '数据导入', attachments: '附件资料', master: '主数据维护',
    configs: '针配置清单', update: '系统更新', about: '关于与更新',
  };
  const label = (v) => {
    if (v === null || v === undefined || v === '') return '';
    if (typeof v === 'boolean') return v ? '是' : '否';
    const s = String(v);
    return LABELS[s] || LABELS[s.toUpperCase()] || s;
  };
  const enumOptions = (values) => values.map(v => ({ value: v, label: label(v) }));
  const roleOptions = () => enumOptions(state.options.roles || []);
  const ENUM_KEYS = ['status', 'level', 'alert', 'source', 'change_type', 'record_type',
    'role', 'role_type', 'channel', 'related_type'];
  const NUM_KEYS = ['qty', 'quantity', 'value', 'prev_month_qty', 'current_qty', 'safety_stock',
    'apply_qty', 'in_qty', 'out_qty', 'suggest_qty', 'total_qty', 'order_count', 'seal_qty', 'gap'];
  const reportCols = (columns) => columns.map(c => ({
    key: c.key, label: c.label, num: NUM_KEYS.includes(c.key),
    format: ENUM_KEYS.includes(c.key) ? (v => badge(v)) : undefined,
  }));

  /* ---------------- HTTP ---------------- */
  async function api(path, opts = {}) {
    const o = { method: opts.method || 'GET', credentials: 'same-origin', headers: {} };
    if (opts.body !== undefined && opts.body !== null) {
      if (opts.body instanceof FormData) o.body = opts.body;
      else { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(opts.body); }
    }
    const r = await fetch(path, o);
    if (r.status === 401 && !path.includes('/auth/login')) {
      showLogin('登录已失效，请重新登录');
      throw new Error('登录已失效');
    }
    let data = null;
    try { data = await r.json(); } catch (_e) { data = {}; }
    if (!r.ok) throw new Error(data.error || `请求失败 (${r.status})`);
    return data;
  }

  function filenameFrom(resp, fallback) {
    const cd = resp.headers.get('Content-Disposition') || '';
    const m = /filename\*=UTF-8''([^;]+)/i.exec(cd);
    if (m) { try { return decodeURIComponent(m[1]); } catch (_e) { /* 落到下面 */ } }
    const m2 = /filename="?([^";]+)"?/i.exec(cd);
    return m2 ? m2[1] : fallback;
  }

  function filenameFromXhr(xhr, fallback) {
    const cd = xhr.getResponseHeader('Content-Disposition') || '';
    const m = /filename\*=UTF-8''([^;]+)/i.exec(cd);
    if (m) { try { return decodeURIComponent(m[1]); } catch (_e) { /* 落到下面 */ } }
    const m2 = /filename="?([^";]+)"?/i.exec(cd);
    return m2 ? m2[1] : fallback;
  }

  function saveBlob(blob, name) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = name; document.body.appendChild(a); a.click();
    a.remove(); setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  /* ---------------- 进度条 ---------------- */
  function progressUI() {
    return { root: $('#progress-root'), fill: $('#progress-fill'), text: $('#progress-text') };
  }
  function progressStart(label) {
    const { root, fill, text } = progressUI();
    root.classList.remove('hidden');
    fill.classList.remove('indeterminate');
    fill.style.width = '0%';
    text.textContent = label;
  }
  function progressSet(percent, label) {
    const { fill, text } = progressUI();
    // 拿不到总大小时走不定长摆动模式
    if (percent === null) { fill.classList.add('indeterminate'); }
    else { fill.classList.remove('indeterminate'); fill.style.width = Math.min(100, percent) + '%'; }
    if (label) text.textContent = label;
  }
  function progressDone(ok, label) {
    const { fill, text } = progressUI();
    fill.classList.remove('indeterminate');
    fill.style.width = ok ? '100%' : '0%';
    text.textContent = label || (ok ? '完成' : '失败');
    setTimeout(() => progressUI().root.classList.add('hidden'), 1400);
  }

  /* XHR 版下载：带真实进度（服务器不给 Content-Length 时自动切摆动模式） */
  function download(url, fallback, opts = {}) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open(opts.method || 'GET', url);
      xhr.responseType = 'blob';
      xhr.withCredentials = true;
      if (opts.body && !(opts.body instanceof FormData)) {
        xhr.setRequestHeader('Content-Type', 'application/json');
      }
      progressStart('准备下载…');
      const send = opts.body instanceof FormData ? opts.body
        : opts.body !== undefined ? JSON.stringify(opts.body) : null;
      if (send) {
        xhr.upload.onprogress = e => {
          if (e.lengthComputable) progressSet(Math.round(e.loaded / e.total * 100), `上传中 ${Math.round(e.loaded / e.total * 100)}%`);
        };
      }
      xhr.onprogress = e => {
        if (e.lengthComputable && e.total) progressSet(Math.round(e.loaded / e.total * 100), `下载中 ${Math.round(e.loaded / e.total * 100)}%`);
        else progressSet(null, '下载中…');
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          progressDone(true, '下载完成');
          saveBlob(xhr.response, filenameFromXhr(xhr, fallback));
          toast('文件已开始下载', 'ok');
          resolve();
        } else {
          progressDone(false, `下载失败 (${xhr.status})`);
          let msg = `导出失败 (${xhr.status})`;
          try { msg = JSON.parse(xhr.responseText).error || msg; } catch (_e) { /* 保持默认 */ }
          reject(new Error(msg));
        }
      };
      xhr.onerror = () => { progressDone(false, '网络错误'); reject(new Error('网络错误，下载中断')); };
      xhr.send(send);
    });
  }

  /* XHR 版上传：文件导入用，进度 + 返回 JSON */
  function upload(url, formData, label = '上传中') {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', url);
      xhr.withCredentials = true;
      progressStart(label + ' 0%');
      xhr.upload.onprogress = e => {
        if (e.lengthComputable) {
          const pct = Math.round(e.loaded / e.total * 100);
          progressSet(pct, `${label} ${pct}%`);
        } else { progressSet(null, label + '…'); }
      };
      const finish = () => {
        let data = null;
        try { data = JSON.parse(xhr.responseText); } catch (_e) { /* 保持 null */ }
        const okStatus = xhr.status >= 200 && xhr.status < 300 && data && data.error === undefined;
        progressDone(okStatus, okStatus ? '处理完成' : `失败 (${xhr.status})`);
        if (okStatus) resolve(data);
        else reject(new Error((data && data.error) || `请求失败 (${xhr.status})`));
      };
      xhr.onload = () => { progressSet(100, '服务器处理中…'); setTimeout(finish, 0); };
      xhr.onerror = () => { progressDone(false, '网络错误'); reject(new Error('网络错误，上传中断')); };
      xhr.send(formData);
    });
  }

  /* ---------------- 通用 UI ---------------- */
  function toast(msg, type = '') {
    const d = document.createElement('div');
    d.className = 'toast ' + type;
    d.textContent = msg;
    $('#toast-root').appendChild(d);
    setTimeout(() => d.remove(), 3200);
  }

  function showLogin(msg = '') {
    $('#login-view').classList.remove('hidden');
    $('#app-shell').classList.add('hidden');
    if (msg) $('#login-error').textContent = msg;
  }

  function badge(s) {
    const v = String(s || '').toUpperCase();
    const zh = label(s);
    const map = { OK: 'badge-ok', DONE: 'badge-ok', LOW: 'badge-low', PENDING: 'badge-low',
      CRITICAL: 'badge-critical', CANCELLED: 'badge-gray', OPEN: 'badge-info', CLOSED: 'badge-gray',
      IN: 'badge-ok', OUT: 'badge-low', ADJUST: 'badge-info', AUTO: 'badge-info', MANUAL: 'badge-gray',
      RECOVERED: 'badge-ok', ORDER: 'badge-info', TX: 'badge-gray', SEAL: 'badge-ok',
      // 接口已返回中文记录时也保持配色一致
      '正常': 'badge-ok', '已完成': 'badge-ok', '已恢复': 'badge-ok', '入库': 'badge-ok',
      '封条记录': 'badge-ok', '低库存': 'badge-low', '待处理': 'badge-low', '出库': 'badge-low',
      '严重不足': 'badge-critical', '已取消': 'badge-gray', '已关闭': 'badge-gray',
      '库存流水': 'badge-gray', '手工录入': 'badge-gray', '未关闭': 'badge-info',
      '盘点调整': 'badge-info', '自动生成': 'badge-info', '预警生成': 'badge-info',
      '更换工单': 'badge-info', 'PIN型号': 'badge-info',
      // 操作日志动作
      POST: 'badge-info', PUT: 'badge-low', DELETE: 'badge-critical', PATCH: 'badge-low',
      '新增': 'badge-info', '修改': 'badge-low', '删除': 'badge-critical' };
    return `<span class="badge ${map[v] || map[zh] || 'badge-gray'}">${esc(zh || '-')}</span>`;
  }

  function tableHtml(cols, rows, opts = {}) {
    if (!rows || !rows.length) return '<div class="table-wrap"><div class="empty">暂无数据</div></div>';
    // 只读角色（qc）不渲染任何行内操作按钮，避免点了才被后端 403
    const actions = canWrite() ? opts.actions : null;
    // actionsBefore 指定把「操作」列插到哪个列之前（默认插在最后）
    let actIdx = cols.length;
    if (actions && opts.actionsBefore) {
      const i = cols.findIndex(c => c.key === opts.actionsBefore);
      if (i >= 0) actIdx = i;
    }
    const th = (c) => `<th class="${c.num ? 'num' : ''}${c.compact ? ' col-id' : ''}">${esc(c.label)}</th>`;
    const actTh = '<th class="actions-col">操作</th>';
    const head = cols.map((c, i) => (i === actIdx ? actTh : '') + th(c)).join('')
      + (actIdx === cols.length && actions ? actTh : '');
    const body = rows.map(r => {
      const cls = opts.rowClass ? opts.rowClass(r) : '';
      const actCell = () => (actions
        ? `<td class="actions">${actions.map((a, i) =>
            `<button class="btn btn-sm ${a.cls || ''}" data-act="${i}">${esc(a.label)}</button>`).join(' ')}</td>`
        : '');
      const tds = cols.map((c, i) => {
        const raw = r[c.key];
        const val = c.format ? c.format(raw, r) : esc(fmt(raw));
        const neg = c.num && typeof raw === 'number' && raw < 0 ? ' neg' : '';
        const td = `<td class="${c.num ? 'num' : ''}${c.compact ? ' col-id' : ''}${neg}">${val}</td>`;
        return (i === actIdx ? actCell() : '') + td;
      }).join('');
      return `<tr class="${cls}" data-row="${esc(JSON.stringify(r))}">${tds}${actIdx === cols.length ? actCell() : ''}</tr>`;
    }).join('');
    return `<div class="table-wrap"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
  }

  function mountTable(target, cols, rows, opts = {}) {
    const node = typeof target === 'string' ? $(target) : target;
    node.innerHTML = tableHtml(cols, rows, opts);
    if (opts.actions && canWrite()) {
      $$('[data-act]', node).forEach(btn => btn.addEventListener('click', async () => {
        const row = JSON.parse(btn.closest('tr').dataset.row);
        const action = opts.actions[Number(btn.dataset.act)];
        try { await action.onClick(row); }
        catch (e) { toast(e.message, 'error'); }
      }));
    }
  }

  function pagerHtml(total, page, size) {
    const pages = Math.max(1, Math.ceil((total || 0) / size));
    return `<div class="pager"><span>共 ${total || 0} 条 / 第 ${page} / ${pages} 页</span><span class="spacer"></span>
      <button class="btn btn-sm" data-page="${page - 1}" ${page <= 1 ? 'disabled' : ''}>上一页</button>
      <button class="btn btn-sm" data-page="${page + 1}" ${page >= pages ? 'disabled' : ''}>下一页</button></div>`;
  }

  function mountPager(target, total, page, size, onGo) {
    const node = typeof target === 'string' ? $(target) : target;
    node.innerHTML = pagerHtml(total, page, size);
    $$('[data-page]', node).forEach(b => b.addEventListener('click', () => {
      const p = Number(b.dataset.page);
      if (p >= 1) onGo(p);
    }));
  }

  function fieldHtml(f) {
    const val = f.value === undefined || f.value === null ? '' : f.value;
    const req = f.required ? 'required' : '';
    const ro = f.readonly ? 'readonly' : '';
    const full = f.full ? ' full' : '';
    let input;
    if (f.type === 'combo') {
      input = comboHtml(f);
    } else if (f.type === 'select') {
      const list = (f.options || []).map(o => {
        const v = typeof o === 'object' ? o.value : o;
        const l = typeof o === 'object' ? o.label : o;
        return `<option value="${esc(v)}" ${String(v) === String(val) ? 'selected' : ''}>${esc(l)}</option>`;
      }).join('');
      input = `<select data-key="${esc(f.key)}" ${req} ${ro}>${f.placeholder ? `<option value="">${esc(f.placeholder)}</option>` : ''}${list}</select>`;
    } else if (f.type === 'textarea') {
      input = `<textarea data-key="${esc(f.key)}" ${req} placeholder="${esc(f.placeholder || '')}">${esc(val)}</textarea>`;
    } else if (f.type === 'static') {
      // 只读展示（如按账号自动带入的操作人）：不带 data-key，不进入提交数据
      input = `<div class="static-value">${esc(val)}</div>`;
    } else if (f.type === 'checkbox') {
      input = `<label class="check"><input type="checkbox" data-key="${esc(f.key)}" ${val ? 'checked' : ''}> ${esc(f.checkLabel || '启用')}</label>`;
    } else if (f.type === 'file') {
      input = `<input type="file" data-key="${esc(f.key)}" ${req} accept="${esc(f.accept || '.jpg,.jpeg,.png,.gif,.bmp,.webp,.pdf,.txt,.csv,.xlsx,.xls,.doc,.docx,.zip')}">`;
    } else {
      const t = f.type || 'text';
      // min === null 表示不限制下限（盘点后库存可为负数）
      const minAttr = f.min === null ? '' : `min="${f.min !== undefined ? f.min : 0}"`;
      input = `<input type="${t}" data-key="${esc(f.key)}" value="${esc(val)}" ${req} ${ro}
        ${t === 'number' ? `${minAttr} step="${f.step || 1}"` : ''}
        placeholder="${esc(f.placeholder || '')}">`;
    }
    return `<div class="field${full}"><span>${esc(f.label)}${f.required ? ' <em class="req">*</em>' : ''}</span>${input}</div>`;
  }

  function openForm({ title, fields, onSubmit, submitText = '保存', wide = false,
    extraHtml = '', onMount = null, collect = null, validate = null }) {
    const root = $('#modal-root');
    root.innerHTML = `<div class="modal-mask"><div class="modal ${wide ? 'wide' : ''}">
      <div class="modal-head"><h3>${esc(title)}</h3><button class="icon-btn" data-close>×</button></div>
      <div class="modal-body"><form id="modal-form"><div class="form-grid">${fields.map(fieldHtml).join('')}</div>
      ${extraHtml}
      <div class="modal-error" id="modal-error"></div></form></div>
      <div class="modal-foot"><button class="btn" data-close>取消</button>
      <button class="btn btn-primary" id="modal-submit">${esc(submitText)}</button></div></div></div>`;
    const close = () => { root.innerHTML = ''; };
    if (onMount) onMount(root);
    attachCombos(root);
    $$('[data-close]', root).forEach(b => b.addEventListener('click', close));
    $('.modal-mask', root).addEventListener('click', e => { if (e.target.classList.contains('modal-mask')) close(); });
    $('#modal-form').addEventListener('submit', e => e.preventDefault());
    $('#modal-submit').addEventListener('click', async () => {
      const data = {};
      $$('[data-key]', root).forEach(el => {
        if (el.type === 'checkbox') data[el.dataset.key] = el.checked;
        else if (el.type === 'file') data[el.dataset.key] = el.files[0] || null;
        else if (el.type === 'number') data[el.dataset.key] = el.value === '' ? '' : Number(el.value);
        else data[el.dataset.key] = el.value;
      });
      if (collect) Object.assign(data, collect(root));
      // 弹窗按钮不在 <form> 内，required 需手动校验
      const missing = $$('[data-key][required]', root).find(el =>
        el.type === 'file' ? !el.files.length : !String(el.value).trim());
      if (missing) { $('#modal-error').textContent = '请填写所有必填项（红色星号）'; return; }
      if (validate) {
        const msg = validate(data);
        if (msg) { $('#modal-error').textContent = msg; return; }
      }
      // 维护数据核实：出现维护数据里没有的新值时，先亮出确认条；
      // 用户看到后再次点「确认并保存」，才把新值写入维护数据并继续提交。
      const news = newMasterValues(root);
      if (news.length && !$('.confirm-bar', root)) {
        $('#modal-error').textContent = '';
        showConfirmBar(root, news);
        return;
      }
      const btn = $('#modal-submit');
      const label0 = btn.dataset.label || btn.textContent;
      btn.disabled = true; btn.textContent = '处理中…';
      try {
        if (news.length) {
          // 组别与「人员与组别」同源：写人员档案；其余类型写维护字典
          const groups = news.filter(n => n.type === 'TEAM_GROUP');
          const masters = news.filter(n => n.type !== 'TEAM_GROUP');
          for (const g of groups) {
            await api('/api/personnel', { method: 'POST',
              body: { name: g.value, role_type: 'GROUP' } });
          }
          if (masters.length) {
            await api('/api/master/confirm', { method: 'POST',
              body: { items: masters.map(n => ({ dict_type: n.type, value: n.value })) } });
          }
          await loadOptions();  // 刷新候选源，避免同一值反复确认
        }
        await onSubmit(data);
        close();
        toast(news.length ? `已新增 ${news.length} 项数据` : '操作成功', 'ok');
        await render();
      } catch (err) {
        $('#modal-error').textContent = err.message;
        btn.disabled = false; btn.textContent = label0;
      }
    });
  }

  function openConfirm(title, message, onOk) {
    const root = $('#modal-root');
    root.innerHTML = `<div class="modal-mask"><div class="modal">
      <div class="modal-head"><h3>${esc(title)}</h3></div>
      <div class="modal-body"><p>${esc(message)}</p><div class="modal-error" id="modal-error"></div></div>
      <div class="modal-foot"><button class="btn" data-close>取消</button>
      <button class="btn btn-danger" id="modal-submit">确认</button></div></div></div>`;
    const close = () => { root.innerHTML = ''; };
    $$('[data-close]', root).forEach(b => b.addEventListener('click', close));
    $('#modal-submit').addEventListener('click', async () => {
      try { await onOk(); close(); toast('操作成功', 'ok'); await render(); }
      catch (e) { $('#modal-error').textContent = e.message; }
    });
  }

  function toFormData(data) {
    const fd = new FormData();
    Object.entries(data).forEach(([k, v]) => {
      if (v === null || v === undefined || v === '') return;
      fd.append(k, v instanceof File ? v : String(v));
    });
    return fd;
  }

  const sel = (key, label, options, opts = {}) => ({ key, label, type: 'select', options, ...opts });

  /* ---------------- 主数据维护：可选已有值，也可手录新值 ----------------
     维护数据存在 master_data 表（HOLDER NO / 盒子名 / 车种 / 组别 / 更换原因）。
     表单里 type=combo 的字段：下拉列出已维护值，同时允许直接输入；
     输入的值不在维护数据里时，提交前必须二次确认，确认后才写入维护数据。 */
  const MASTER_TYPE_ZH = { HOLDER_NO: 'HOLDER NO', BOX_NAME: '盒子名', CAR_MODEL: '车种',
    TEAM_GROUP: '组别', REASON: '更换原因' };
  const MASTER_MAP = { holder_no: 'HOLDER_NO', box_name: 'BOX_NAME', car_model: 'CAR_MODEL',
    team_group: 'TEAM_GROUP', reason: 'REASON' };
  const MASTER_LABEL = { ACTIVE: '已生效', PENDING: '待核实', ARCHIVED: '已停用' };
  const MASTER_SOURCE = { MANUAL: '手工新增', HISTORY: '历史回填', FORM: '表单录入', IMPORT: '批量导入' };
  const masterValues = (type) => (state.options.master || {})[type] || [];
  const combo = (key, label, options, opts = {}) => ({
    key, label, type: 'combo', options, master: MASTER_MAP[key], ...opts });

  function comboHtml(f) {
    const val = f.value === undefined || f.value === null ? '' : f.value;
    const list = (f.options || []).map(o => (typeof o === 'object' ? o : { value: o, label: o }));
    const items = list.map(o => `<div class="combo-item" data-value="${esc(o.value)}">${esc(o.label)}</div>`).join('');
    // 批次明细行用 data-row-key 收集（与其它行同名不冲突），主表单字段用 data-key
    const keyAttr = f.rowKey ? `data-row-key="${esc(f.rowKey)}"` : `data-key="${esc(f.key)}"`;
    return `<div class="combo" data-combo data-master="${esc(f.master || MASTER_MAP[f.key] || '')}">
      <input type="text" ${keyAttr} value="${esc(val)}" ${f.required ? 'required' : ''}
        ${f.readonly ? 'readonly' : ''} autocomplete="off"
        placeholder="${esc(f.placeholder || '可选择已有值，也可直接输入新值')}">
      <button type="button" class="combo-btn" data-combo-toggle aria-label="展开候选值" tabindex="-1">▾</button>
      <div class="combo-panel hidden" data-combo-panel>${items || '<div class="combo-empty">暂无可选值，可直接输入</div>'}</div>
    </div>`;
  }

  // 事件委托挂一次，动态新增的 combo（批次明细行）同样生效
  function attachCombos(root) {
    const closeAll = (except) => $$('[data-combo]', root).forEach(c => {
      if (c !== except) $('[data-combo-panel]', c).classList.add('hidden');
    });
    const render = (c) => {
      const input = $('input', c);
      const panel = $('[data-combo-panel]', c);
      const kw = input.value.trim().toLowerCase();
      const all = $$('.combo-item', c).map(el => ({ value: el.dataset.value, label: el.textContent.trim() }));
      // 候选源固定在首次打开时的 DOM 快照上，避免过滤时把选项本身删掉
      const pool = c.__pool || (c.__pool = all);
      const matched = pool.filter(o => !kw || o.value.toLowerCase().includes(kw));
      const exact = pool.some(o => o.value.toLowerCase() === kw);
      panel.innerHTML = (matched.length
        ? matched.map(o => `<div class="combo-item" data-value="${esc(o.value)}">${esc(o.label)}</div>`).join('')
        : '<div class="combo-empty">维护数据里没有匹配项</div>')
        + (kw && !exact
          ? `<div class="combo-new">＋ 保存时新增「<b>${esc(input.value.trim())}</b>」，需二次确认</div>` : '');
      panel.classList.remove('hidden');
    };
    root.addEventListener('focusin', e => {
      const c = e.target.closest('[data-combo]');
      if (c && e.target === $('input', c)) { closeAll(c); render(c); }
    });
    root.addEventListener('input', e => {
      const c = e.target.closest('[data-combo]');
      if (!c || e.target !== $('input', c)) return;
      // 值一变就要重新核实，撤销上一次的确认态
      delete root.dataset.confirmed;
      const bar = $('.confirm-bar', root);
      if (bar) bar.remove();
      const btn = $('#modal-submit', root);
      if (btn && btn.dataset.label) btn.textContent = btn.dataset.label;
      // 从候选里点选后不该再弹面板（这里由下面的 click 处理器置位）
      if (c.__skipRender) { c.__skipRender = false; return; }
      render(c);
    });
    root.addEventListener('click', e => {
      const toggle = e.target.closest('[data-combo-toggle]');
      if (toggle) {
        const c = toggle.closest('[data-combo]');
        const panel = $('[data-combo-panel]', c);
        if (panel.classList.contains('hidden')) { closeAll(c); render(c); }
        else panel.classList.add('hidden');
        return;
      }
      const item = e.target.closest('.combo-item');
      if (item) {
        const c = item.closest('[data-combo]');
        const input = $('input', c);
        input.value = item.dataset.value;
        $('[data-combo-panel]', c).classList.add('hidden');
        c.__skipRender = true;  // 选中已有值不属于手录，别再展开候选面板
        input.dispatchEvent(new Event('input', { bubbles: true }));
        return;
      }
      if (!e.target.closest('[data-combo]')) closeAll(null);
    });
  }

  // 收集本表单里「不在候选源中」的取值（按类型去重）
  // 组别例外：候选源是「人员与组别」页的组别档案，不是维护字典
  function newMasterValues(root) {
    const out = [];
    $$('[data-combo]', root).forEach(c => {
      const input = $('input', c);
      if (!input) return;
      const type = c.dataset.master || MASTER_MAP[input.dataset.key || input.dataset.rowKey];
      if (!type) return;
      const v = String(input.value || '').trim();
      if (!v) return;
      const pool = type === 'TEAM_GROUP' ? groupOptions() : masterValues(type);
      const known = pool.some(x => String(x).toLowerCase() === v.toLowerCase());
      const dup = out.some(o => o.type === type && o.value.toLowerCase() === v.toLowerCase());
      if (!known && !dup) out.push({ type, value: v });
    });
    return out;
  }

  function showConfirmBar(root, news) {
    const form = $('#modal-form', root);
    let bar = $('.confirm-bar', root);
    if (!bar) {
      bar = document.createElement('div');
      bar.className = 'confirm-bar';
      form.insertBefore(bar, $('#modal-error', root));
    }
    bar.innerHTML = `<b>检测到 ${news.length} 个候选里还没有的值，请核实后再保存</b>
      <ul>${news.map(n => `<li>${esc(MASTER_TYPE_ZH[n.type] || n.type)}：<b>${esc(n.value)}</b></li>`).join('')}</ul>
      <div class="hint-line">点「确认并保存」＝ 认可这些值正确，写入主数据维护并继续保存本单据；点「取消」可返回修改。</div>`;
    const btn = $('#modal-submit', root);
    if (!btn.dataset.label) btn.dataset.label = btn.textContent;
    btn.textContent = '确认并保存';
  }
  const pinOptions = () => (state.options.pins || []).map(p => {
    // /api/meta/options 的 pins 同时返回 value 与 pin_no，两种结构都兼容
    const v = p.pin_no || p.value;
    return { value: v, label: `${v} (${p.spec || ''})` };
  });
  const peopleOptions = (kind) => state.options[kind] || [];
  const groupOptions = () => state.options.groups || [];

  /* ---------------- SVG 图表 ---------------- */
  function lineChart(points, labelKey = 'label', valueKey = 'qty') {
    if (!points || !points.length) return '<div class="empty">该区间暂无出库数据</div>';
    const W = 680, H = 220, L = 46, R = 16, T = 16, B = 36;
    const vals = points.map(p => Number(p[valueKey]) || 0);
    const max = Math.max(1, ...vals) * 1.15;
    const x = i => L + (points.length === 1 ? (W - L - R) / 2 : i * (W - L - R) / (points.length - 1));
    const y = v => T + (H - T - B) * (1 - v / max);
    const grids = [0, .25, .5, .75, 1].map(t => {
      const gy = T + (H - T - B) * t;
      const gv = Math.round(max * (1 - t));
      return `<line class="chart-grid" x1="${L}" y1="${gy}" x2="${W - R}" y2="${gy}"/>
              <text class="chart-label" x="${L - 6}" y="${gy + 4}" text-anchor="end">${gv}</text>`;
    }).join('');
    const line = points.map((p, i) => `${x(i)},${y(Number(p[valueKey]) || 0)}`).join(' ');
    const area = `${L},${H - B} ${line} ${x(points.length - 1)},${H - B}`;
    const dots = points.map((p, i) => `<circle class="chart-dot" cx="${x(i)}" cy="${y(Number(p[valueKey]) || 0)}" r="3.5"><title>${esc(p[labelKey])}: ${esc(p[valueKey])}</title></circle>`).join('');
    const step = Math.max(1, Math.ceil(points.length / 8));
    const labels = points.map((p, i) => i % step === 0 || i === points.length - 1
      ? `<text class="chart-label" x="${x(i)}" y="${H - 12}" text-anchor="middle">${esc(String(p[labelKey]).slice(5))}</text>` : '').join('');
    return `<svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="消耗趋势图">
      ${grids}<line class="chart-axis" x1="${L}" y1="${H - B}" x2="${W - R}" y2="${H - B}"/>
      <polygon class="chart-area" points="${area}"/><polyline class="chart-line" points="${line}"/>
      ${dots}${labels}</svg>`;
  }

  function barChart(items, nameKey, valueKey, red = false) {
    if (!items || !items.length) return '<div class="empty">暂无数据</div>';
    const max = Math.max(1, ...items.map(i => Number(i[valueKey]) || 0));
    return items.map(i => `<div class="bar-row">
      <div class="bar-name" title="${esc(i[nameKey])}">${esc(i[nameKey])}</div>
      <div class="bar-track"><div class="bar-fill ${red ? 'red' : ''}" style="width:${(Number(i[valueKey]) || 0) / max * 100}%"></div></div>
      <div class="bar-value">${esc(i[valueKey])}</div></div>`).join('');
  }

  function gauge(ratio) {
    const pct = Math.max(0, Math.min(100, Math.round(ratio * 100)));
    const len = Math.PI * 80;
    const color = pct >= 80 ? '#16a34a' : pct >= 50 ? '#d97706' : '#dc2626';
    return `<svg viewBox="0 0 200 122" role="img" aria-label="库存健康率">
      <path d="M 20 100 A 80 80 0 0 1 180 100" fill="none" stroke="#e6edf5" stroke-width="16" stroke-linecap="round"/>
      <path d="M 20 100 A 80 80 0 0 1 180 100" fill="none" stroke="${color}" stroke-width="16"
        stroke-linecap="round" stroke-dasharray="${len * pct / 100} ${len}"/>
      <text class="gauge-num" x="100" y="88" text-anchor="middle">${pct}%</text>
      <text class="gauge-label" x="100" y="112" text-anchor="middle">库存健康率</text></svg>`;
  }

  /* ---------------- 视图：驾驶舱 ---------------- */
  async function viewDashboard(el) {
    const q = qs({ period: state.dashPeriod, date: state.dashDate });
    const [k, s] = await Promise.all([api('/api/reports/kpi?' + q), api('/api/inventory/stats')]);
    const total = s.pin_types || 0;
    const healthy = total - (s.low_stock || 0);
    el.innerHTML = `
      <div class="toolbar">
        <div class="field"><span>统计周期</span>
          <select id="dash-period">${Object.entries(state.options.periods || { month: '月报' })
            .map(([v, l]) => `<option value="${v}" ${v === state.dashPeriod ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></div>
        <div class="field"><span>基准日期</span><input type="date" id="dash-date" value="${esc(state.dashDate || today())}"></div>
        <button class="btn btn-primary" id="dash-refresh">刷新</button>
        <span class="card-sub">${esc(k.period_label)} · 生成于 ${esc(k.generated_at)}</span>
      </div>
      <div class="kpi-grid">${k.cards.map(c => `<div class="kpi ${c.key === 'low' && c.value > 0 ? 'warn' : ''}">
        <div class="label">${esc(c.label)}</div><div class="value">${esc(c.value)}<span class="unit">${esc(c.unit)}</span></div></div>`).join('')}</div>
      <div class="grid grid-2">
        <div class="card"><div class="card-head"><h3>PIN 消耗趋势</h3><span class="spacer"></span><span class="card-sub">出库数量 / ${esc(state.dashPeriod)}</span></div>${lineChart(k.trend)}</div>
        <div class="card"><div class="card-head"><h3>库存健康度</h3></div>
          <div class="gauge-wrap">${gauge(total ? healthy / total : 1)}
            <div><p class="hint">型号总数：${total}<br>正常型号：${healthy}<br>低库存型号：${esc(s.low_stock)}<br>库存合计：${esc(s.total_qty)} PCS<br>当月入库：${esc(s.month_in)} / 出库：${esc(s.month_out)}</p></div></div>
          <div class="divider"></div><h3 style="font-size:14px;margin:0 0 10px">低库存明细</h3>
          ${k.low_stock.length ? barChart(k.low_stock.slice(0, 8), 'pin_no', 'current_qty', true) : '<div class="empty">当前无低库存</div>'}
        </div>
      </div>
      <div class="grid grid-2">
        <div class="card"><div class="card-head"><h3>TOP 10 更换型号</h3><span class="spacer"></span><span class="card-sub">按更换数量</span></div>
          ${barChart(k.top_pins, 'pin_no', 'qty')}</div>
        <div class="card"><div class="card-head"><h3>各班组更换频率</h3></div>
          <div id="dash-teams"></div></div>
      </div>`;
    mountTable($('#dash-teams', el), [
      { key: 'team_group', label: '班组' }, { key: 'order_count', label: '工单数', num: true },
      { key: 'qty', label: '更换数量', num: true },
    ], k.teams);
    $('#dash-refresh', el).addEventListener('click', () => {
      state.dashPeriod = $('#dash-period', el).value;
      state.dashDate = $('#dash-date', el).value;
      render();
    });
  }

  /* ---------------- 视图：库存看板 ---------------- */
  async function viewBoard(el) {
    const f = state.filters.board || {};
    const d = await api('/api/inventory/board?' + qs({ ...f, page: state.page, size: state.size }));
    const s = await api('/api/inventory/stats');
    const healthy = (s.pin_types || 0) - (s.low_stock || 0);
    el.innerHTML = `
      <div class="card"><div class="card-head"><h2>库存实时看板</h2><span class="spacer"></span>
        <span class="card-sub">统计月份 ${esc(d.ym)} · 低库存自动高亮</span></div>
        <div class="gauge-wrap">${gauge(s.pin_types ? healthy / s.pin_types : 1)}
          <div class="hint">型号 ${s.pin_types} 项 · 正常 ${healthy} 项 · 预警 ${s.low_stock} 项<br>
          当月入库 ${s.month_in} PCS · 当月出库 ${s.month_out} PCS · 未结申请 ${s.open_requests} 单</div></div></div>
      <div class="card">
        <div class="toolbar">
          <div class="field grow"><span>关键字（型号/规格/供应商）</span><input type="text" id="b-key" value="${esc(f.keyword || '')}" placeholder="输入后回车查询"></div>
          <label class="check"><input type="checkbox" id="b-alert" ${f.only_alert ? 'checked' : ''}> 仅看预警</label>
          <button class="btn btn-primary" id="b-search">查询</button>
          <button class="btn" id="b-rollover" data-write>月度结转</button>
          <button class="btn" id="b-export">导出看板 Excel</button>
        </div>
        <div id="b-table"></div><div id="b-pager"></div>
      </div>`;
    const cols = [
      { key: 'pin_no', label: 'PIN NO' }, { key: 'spec', label: '规格描述' },
      { key: 'prev_month_qty', label: '前月在库', num: true }, { key: 'current_qty', label: '现在库', num: true },
      { key: 'safety_stock', label: '安全在库', num: true }, { key: 'apply_qty', label: '申请数量', num: true },
      { key: 'in_qty', label: '入库量', num: true }, { key: 'out_qty', label: '出库量', num: true },
      { key: 'status', label: '状态', format: v => badge(v) },
      { key: 'suggest_qty', label: '建议采购', num: true },
      { key: 'updated_at', label: '更新时间' },
    ];
    mountTable($('#b-table', el), cols, d.items, {
      rowClass: r => r.alert ? 'row-alert' : '',
      actions: [
        { label: '入库', cls: 'btn-primary', onClick: r => txForm(r, 'IN') },
        { label: '出库', onClick: r => txForm(r, 'OUT') },
        { label: '盘点', onClick: r => txForm(r, 'ADJUST') },
        { label: '安全库存', onClick: r => openForm({
          title: `设置安全在库 · ${r.pin_no}`,
          fields: [{ key: 'safety_stock', label: '安全在库阈值', type: 'number', value: r.safety_stock, required: true }],
          onSubmit: data => api(`/api/pins/${encodeURIComponent(r.pin_no)}`, { method: 'PUT', body: data }) }) },
        { label: '采购申请', onClick: r => openForm({
          title: `新建采购申请 · ${r.pin_no}`,
          fields: [{ key: 'qty', label: '申请数量', type: 'number', value: r.suggest_qty || 1, required: true },
                   { key: 'note', label: '备注', full: true }],
          onSubmit: data => api('/api/inventory/purchase-requests', { method: 'POST', body: { ...data, pin_no: r.pin_no } }) }) },
      ],
    });
    mountPager($('#b-pager', el), d.total, d.page, d.size, p => { state.page = p; render(); });
    $('#b-search', el).addEventListener('click', () => {
      state.filters.board = { keyword: $('#b-key', el).value.trim(),
        only_alert: $('#b-alert', el).checked ? '1' : '' };
      state.page = 1; render();
    });
    $('#b-key', el).addEventListener('keydown', e => { if (e.key === 'Enter') $('#b-search', el).click(); });
    $('#b-rollover', el).addEventListener('click', () => openConfirm('月度结转',
      '将现在库结转为下月前月在库，并生成当月库存快照。确认执行？',
      () => api('/api/inventory/rollover', { method: 'POST', body: { ym: d.ym } })));
    $('#b-export', el).addEventListener('click', () => download(
      '/api/export/report?type=inventory_monthly&format=xlsx', '库存看板.xlsx').catch(e => toast(e.message, 'error')));
  }

  function txForm(r, type) {
    const label = { IN: '入库（采购到货）', OUT: '出库（领用更换）', ADJUST: '盘点调整' }[type];
    openForm({
      title: `${label} · ${r.pin_no}`,
      fields: [
        { key: 'pin_no', label: 'PIN NO', value: r.pin_no, readonly: true },
        { key: 'quantity', label: type === 'ADJUST' ? '盘点后实际库存（可为负数）' : '数量', type: 'number', value: type === 'ADJUST' ? r.current_qty : 1, required: true, min: type === 'ADJUST' ? null : 0 },
        { key: 'note', label: '备注', full: true, placeholder: '可填写到货单号 / 领用人 / 盘点说明' },
      ],
      onSubmit: data => api('/api/inventory/transactions', { method: 'POST',
        body: { ...data, pin_no: r.pin_no, change_type: type } }),
    });
  }

  /* ---------------- 视图：基础数据 ---------------- */
  async function viewPins(el) {
    const [p, people, users] = await Promise.all([
      api('/api/pins?size=1000'), api('/api/personnel?size=1000'), api('/api/users?size=1000').catch(() => ({ items: [] })),
    ]);
    el.innerHTML = `
      <div class="card"><div class="card-head"><h2>PIN 型号库 / 安全库存</h2><span class="spacer"></span>
        <button class="btn btn-primary btn-sm" id="p-add" data-write>新增型号</button>
        <button class="btn btn-sm" id="p-export">导出型号清单</button></div>
        <div class="toolbar"><div class="field grow"><span>搜索型号</span><input id="p-key" placeholder="PIN NO / 规格 / 供应商"></div>
          <button class="btn" id="p-search">查询</button></div>
        <div id="p-table"></div></div>
      <div class="card"><div class="card-head"><h3>从 Excel 台账导入 PIN 型号</h3></div>
        <div class="file-row"><input type="file" id="p-file" accept=".xlsx,.xlsm,.csv">
          <label class="check"><input type="checkbox" id="p-initial"> 按期初数量生成入库流水</label>
          <button class="btn btn-primary" id="p-import" data-write>导入台账</button></div>
        <p class="hint">自动识别标题行与列名：PIN NO / 规格描述 / 安全在库 / 前月在库 / 现在库 / 供应商 / HOLDER NO；同名型号按最新台账更新。</p></div>
      <div class="grid grid-2">
        <div class="card"><div class="card-head"><h3>人员与组别</h3><span class="spacer"></span>
          <button class="btn btn-primary btn-sm" id="pe-add" data-write>新增人员</button></div><div id="pe-table"></div></div>
        <div class="card"><div class="card-head"><h3>系统用户</h3><span class="spacer"></span>
          <button class="btn btn-primary btn-sm" id="u-add" data-write>新增用户</button></div><div id="u-table"></div></div>
      </div>`;
    mountTable($('#p-table', el), [
      { key: 'pin_no', label: 'PIN NO' }, { key: 'spec', label: '规格描述' },
      { key: 'safety_stock', label: '安全在库', num: true }, { key: 'current_qty', label: '现在库', num: true },
      { key: 'prev_month_qty', label: '前月在库', num: true }, { key: 'supplier', label: '供应商' },
      { key: 'holder_no', label: 'HOLDER NO' }, { key: 'unit', label: '单位' },
      { key: 'updated_at', label: '更新时间' },
      { key: 'alert', label: '预警', format: v => v ? badge('LOW') : badge('OK') },
    ], p.items, {
      rowClass: r => r.alert ? 'row-alert' : '',
      actions: [
        { label: '编辑', onClick: r => openForm({ title: '编辑型号 · ' + r.pin_no, fields: [
          { key: 'spec', label: '规格描述', value: r.spec, full: true },
          { key: 'safety_stock', label: '安全在库', type: 'number', value: r.safety_stock },
          { key: 'supplier', label: '供应商', value: r.supplier },
          { key: 'holder_no', label: 'HOLDER NO', value: r.holder_no },
          { key: 'unit', label: '单位', value: r.unit }, { key: 'category', label: '分类', value: r.category },
          { key: 'remark', label: '备注', value: r.remark, full: true }],
          onSubmit: data => api(`/api/pins/${encodeURIComponent(r.pin_no)}`, { method: 'PUT', body: data }) }) },
        { label: '删除', cls: 'btn-danger', onClick: r => openConfirm('删除型号',
          `确认停用型号 ${r.pin_no}？历史流水与工单会保留。`,
          () => api(`/api/pins/${encodeURIComponent(r.pin_no)}`, { method: 'DELETE' })) },
      ],
    });
    // 人员表不再展示「组别」：组别由登录账号（系统用户）携带，需要时按组别账号登录即可
    mountTable($('#pe-table', el), [
      { key: 'name', label: '姓名' }, { key: 'role_type', label: '类别', format: v => badge(v) },
      { key: 'active', label: '状态', format: v => v ? badge('OK') : badge('CLOSED') },
    ], people.items, { actions: [
      { label: '停用', cls: 'btn-danger', onClick: r => openConfirm('停用人员', `确认停用 ${r.name}？停用后不再出现在技术/QC 下拉里。`,
        () => api(`/api/personnel/${r.person_id}`, { method: 'DELETE' })) },
      { label: '删除', cls: 'btn-danger', onClick: r => openConfirm('删除人员', `确认彻底删除 ${r.name}？历史单据里的姓名字样会保留，但该人不再出现在任何下拉中。`,
        () => api(`/api/personnel/${r.person_id}?hard=1`, { method: 'DELETE' })) },
    ] });
    mountTable($('#u-table', el), [
      { key: 'username', label: '账号' }, { key: 'name', label: '姓名' },
      { key: 'role', label: '角色', format: v => badge(v) }, { key: 'team_group', label: '班组' },
      { key: 'active', label: '状态', format: v => v ? badge('OK') : badge('CLOSED') },
    ], users.items, { actions: [
      { label: '改密/编辑', onClick: r => openForm({ title: '编辑用户 · ' + r.username, fields: [
        { key: 'name', label: '姓名', value: r.name }, { key: 'role', label: '角色', type: 'select',
          options: roleOptions(), value: r.role },
        { key: 'team_group', label: '班组', value: r.team_group },
        { key: 'password', label: '新密码（留空不改）', type: 'password' }],
        onSubmit: data => api(`/api/users/${r.user_id}`, { method: 'PUT', body: data }) }) },
      { label: '删除', cls: 'btn-danger', onClick: r => openConfirm('删除账号',
        `确认删除账号 ${r.username}（${r.name}）？删除后该账号无法登录，操作日志保留。`,
        () => api(`/api/users/${r.user_id}`, { method: 'DELETE' })) },
    ] });
    $('#p-add', el).addEventListener('click', () => openForm({ title: '新增 PIN 型号', fields: [
      { key: 'pin_no', label: 'PIN NO', required: true },
      { key: 'safety_stock', label: '安全在库', type: 'number', value: 0 },
      { key: 'spec', label: '规格描述', full: true },
      { key: 'supplier', label: '供应商' }, { key: 'holder_no', label: 'HOLDER NO' },
      { key: 'prev_month_qty', label: '前月在库', type: 'number', value: 0 },
      { key: 'current_qty', label: '现在库', type: 'number', value: 0 },
      { key: 'unit', label: '单位', value: 'PCS' }, { key: 'remark', label: '备注', full: true },
    ], onSubmit: data => api('/api/pins', { method: 'POST', body: data }) }));
    $('#p-search', el).addEventListener('click', async () => {
      const kw = $('#p-key', el).value.trim();
      const res = await api('/api/pins?' + qs({ keyword: kw, size: 1000 }));
      const node = $('#p-table', el);
      mountTable(node, [
        { key: 'pin_no', label: 'PIN NO' }, { key: 'spec', label: '规格描述' },
        { key: 'safety_stock', label: '安全在库', num: true }, { key: 'current_qty', label: '现在库', num: true },
        { key: 'supplier', label: '供应商' }, { key: 'updated_at', label: '更新时间' },
        { key: 'alert', label: '预警', format: v => v ? badge('LOW') : badge('OK') },
      ], res.items, { rowClass: r => r.alert ? 'row-alert' : '' });
    });
    $('#p-export', el).addEventListener('click', () => download(
      '/api/export/report?type=inventory_monthly&format=xlsx', 'PIN型号清单.xlsx').catch(e => toast(e.message, 'error')));
    $('#p-import', el).addEventListener('click', async () => {
      const file = $('#p-file', el).files[0];
      if (!file) return toast('请先选择台账文件', 'error');
      const fd = new FormData();
      fd.append('file', file);
      if ($('#p-initial', el).checked) fd.append('initial_tx', '1');
      try {
        const d = await api('/api/import/ledger', { method: 'POST', body: fd });
        toast(`导入完成：新增 ${d.created} / 更新 ${d.updated} / 失败 ${d.failed}`, 'ok');
        await render();
        await loadOptions();
      } catch (e) { toast(e.message, 'error'); }
    });
    // 不再让人员绑定组别：组别跟着登录账号走，这里只维护姓名与类别
    $('#pe-add', el).addEventListener('click', () => openForm({ title: '新增人员 / 组别', fields: [
      { key: 'name', label: '姓名或组别名', required: true },
      { key: 'role_type', label: '类别', type: 'select', options: enumOptions(['TECH', 'QC', 'GROUP']), value: 'TECH' },
    ], onSubmit: data => api('/api/personnel', { method: 'POST', body: data }) }));
    $('#u-add', el).addEventListener('click', () => openForm({ title: '新增系统用户', fields: [
      { key: 'username', label: '登录账号', required: true },
      { key: 'password', label: '初始密码', type: 'password', required: true },
      { key: 'name', label: '姓名', required: true },
      { key: 'role', label: '角色', type: 'select', options: roleOptions(), value: 'technician' },
      { key: 'team_group', label: '班组' }, { key: 'email', label: '邮箱' },
    ], onSubmit: data => api('/api/users', { method: 'POST', body: data }) }));
  }

  /* ---------------- 视图：出入库流水 ---------------- */
  async function viewTransactions(el) {
    const f = state.filters.tx || {};
    const [d, pr] = await Promise.all([
      api('/api/inventory/transactions?' + qs({ ...f, page: state.page, size: state.size })),
      api('/api/inventory/purchase-requests?size=1000'),
    ]);
    el.innerHTML = `
      <div class="card"><div class="card-head"><h2>入库 / 出库流水</h2><span class="spacer"></span>
        <button class="btn btn-primary btn-sm" id="t-add" data-write>登记流水</button></div>
        <div class="toolbar">
          <div class="field"><span>PIN NO</span><select id="t-pin"><option value="">全部</option>
            ${pinOptions().map(o => `<option value="${esc(o.value)}" ${f.pin_no === o.value ? 'selected' : ''}>${esc(o.label)}</option>`).join('')}</select></div>
          <div class="field"><span>变动类型</span><select id="t-type"><option value="">全部</option>
            <option value="IN" ${f.change_type === 'IN' ? 'selected' : ''}>入库</option>
            <option value="OUT" ${f.change_type === 'OUT' ? 'selected' : ''}>出库</option>
            <option value="ADJUST" ${f.change_type === 'ADJUST' ? 'selected' : ''}>盘点</option></select></div>
          <div class="field"><span>起始日期</span><input type="date" id="t-from" value="${esc(f.date_from || '')}"></div>
          <div class="field"><span>结束日期</span><input type="date" id="t-to" value="${esc(f.date_to || '')}"></div>
          <div class="field"><span>操作人</span><input id="t-op" value="${esc(f.operator || '')}"></div>
          <button class="btn btn-primary" id="t-search">查询</button>
          <button class="btn" id="t-export">导出 Excel</button>
        </div>
        <div id="t-table"></div><div id="t-pager"></div></div>
      <div class="card"><div class="card-head"><h3>采购申请</h3><span class="spacer"></span>
        <button class="btn btn-primary btn-sm" id="pr-add" data-write>新建申请</button></div><div id="pr-table"></div></div>`;
    mountTable($('#t-table', el), [
      { key: 'tx_id', label: '流水ID', num: true }, { key: 'tx_time', label: '操作时间' },
      { key: 'pin_no', label: 'PIN NO' }, { key: 'spec', label: '规格' },
      { key: 'change_type', label: '类型', format: v => badge(v) },
      { key: 'quantity', label: '变动数量', num: true }, { key: 'balance_after', label: '变动后库存', num: true },
      { key: 'related_order_id', label: '关联工单', num: true }, { key: 'operator', label: '操作人' },
      { key: 'note', label: '备注' },
    ], d.items);
    mountPager($('#t-pager', el), d.total, d.page, d.size, p => { state.page = p; render(); });
    mountTable($('#pr-table', el), [
      { key: 'request_id', label: '申请ID', num: true }, { key: 'request_date', label: '申请日期' },
      { key: 'pin_no', label: 'PIN NO' }, { key: 'qty', label: '数量', num: true },
      { key: 'source', label: '来源', format: v => badge(v) }, { key: 'status', label: '状态', format: v => badge(v) },
      { key: 'operator', label: '操作人' }, { key: 'created_at', label: '申请时间' }, { key: 'note', label: '备注' },
    ], pr.items, { actions: [
      { label: '到货入库并关闭', cls: 'btn-primary', onClick: r => openConfirm('采购到货',
        `确认按申请数量 ${r.qty} 生成入库流水并关闭申请？`,
        () => api(`/api/inventory/purchase-requests/${r.request_id}/close`, { method: 'POST', body: { receive: true } })) },
      { label: '关闭', onClick: r => api(`/api/inventory/purchase-requests/${r.request_id}/close`, { method: 'POST', body: {} }) },
    ] });
    $('#t-search', el).addEventListener('click', () => {
      state.filters.tx = { pin_no: $('#t-pin', el).value,
        change_type: $('#t-type', el).value, date_from: $('#t-from', el).value,
        date_to: $('#t-to', el).value, operator: $('#t-op', el).value.trim() };
      state.page = 1; render();
    });
    $('#t-export', el).addEventListener('click', () => download('/api/export/query', '流水导出.xlsx', {
      method: 'POST', body: { entity: 'transactions', format: 'xlsx', filters: { ...state.filters.tx, size: 1000 } },
    }).catch(e => toast(e.message, 'error')));
    $('#t-add', el).addEventListener('click', () => openForm({ title: '登记库存流水', fields: [
      sel('pin_no', 'PIN NO', pinOptions(), { required: true }),
      sel('change_type', '变动类型', [{ value: 'IN', label: '入库' }, { value: 'OUT', label: '出库' }, { value: 'ADJUST', label: '盘点调整' }], { value: 'IN' }),
      { key: 'quantity', label: '数量', type: 'number', value: 1, required: true },
      { key: '_operator', label: '操作人', type: 'static', value: `${state.user.name}（按登录账号自动记录，无需填写）` },
      { key: 'note', label: '备注', full: true },
    ], onMount: root => {
      // 选「盘点调整」时放开下限（盘点后库存可为负），其它类型仍是正整数
      const typeSel = $('[data-key="change_type"]', root);
      const qty = $('[data-key="quantity"]', root);
      const sync = () => {
        const adj = typeSel.value === 'ADJUST';
        if (adj) qty.removeAttribute('min'); else qty.setAttribute('min', '0');
        const span = qty.closest('.field').querySelector('span');
        span.innerHTML = (adj ? '盘点后库存（可为负数）' : '数量') + ' <em class="req">*</em>';
      };
      typeSel.addEventListener('change', sync); sync();
    }, onSubmit: data => api('/api/inventory/transactions', { method: 'POST', body: data }) }));
    $('#pr-add', el).addEventListener('click', () => openForm({ title: '新建采购申请', fields: [
      sel('pin_no', 'PIN NO', pinOptions(), { required: true }),
      { key: 'qty', label: '申请数量', type: 'number', value: 1, required: true },
      { key: 'request_date', label: '申请日期', type: 'date', value: today() },
      { key: '_operator', label: '操作人', type: 'static', value: `${state.user.name}（按登录账号自动记录，无需填写）` },
      { key: 'note', label: '备注', full: true },
    ], onSubmit: data => api('/api/inventory/purchase-requests', { method: 'POST', body: data }) }));
  }

  /* ---------------- 多 PIN 批次工单 ---------------- */
  function orderLineHtml() {
    const opts = pinOptions().map(o => `<option value="${esc(o.value)}">${esc(o.label)}</option>`).join('');
    return `<div class="pin-line pin-line-4" data-line>
      <div class="field"><span>PIN NO <em class="req">*</em></span><select data-row-key="pin_no">${opts}</select></div>
      <div class="field"><span>更换数量 <em class="req">*</em></span><input type="number" data-row-key="quantity" min="1" step="1" value="1"></div>
      <div class="field pin-needle"><span>PIN针 NO</span><input type="text" data-row-key="pin_needle_no" autocomplete="off" placeholder="输入 PIN 针编号"></div>
      <div class="field grow"><span>更换原因</span>
        ${comboHtml({ key: 'reason', rowKey: 'reason', master: 'REASON', options: masterValues('REASON'),
          placeholder: '选择或输入原因' })}</div>
      <button type="button" class="btn btn-sm btn-danger" data-del>删除</button>
    </div>`;
  }

  function openOrderBatchForm() {
    const extraHtml = `<div class="pin-lines-head">
        <h4>更换 PIN 明细 <em class="req">*</em>（同一 HOLDER NO 可添加多个 PIN NO，整批共用 1 张封条）</h4>
        <button type="button" class="btn btn-sm" id="add-pin">＋ 添加 PIN NO</button></div>
      <div id="pin-lines">${orderLineHtml()}</div>`;
    openForm({
      title: '新建 PIN 更换工单（多 PIN 批次）', wide: true, submitText: '保存批次',
      fields: [
        { key: 'order_date', label: '日期', type: 'date', value: today(), required: true },
        combo('team_group', '组别', groupOptions()),
        combo('car_model', '车种', masterValues('CAR_MODEL'), { placeholder: '如 车型X' }),
        combo('holder_no', 'HOLDER NO', masterValues('HOLDER_NO'), { placeholder: '选择或输入 HOLDER NO' }),
        combo('box_name', '盒子名', masterValues('BOX_NAME'), { placeholder: '选择或输入盒子名' }),
        sel('tech_owner', '生产技术担当', peopleOptions('tech_owners')),
        sel('qc_owner', 'QC 担当者', peopleOptions('qc_owners')),
        { key: '_operator', label: '操作人', type: 'static', value: `${state.user.name}（按登录账号自动记录，无需填写）` },
        { key: 'remark', label: '备注', full: true },
      ],
      extraHtml,
      onMount: root => {
        const box = $('#pin-lines', root);
        $('#add-pin', root).addEventListener('click', () => box.insertAdjacentHTML('beforeend', orderLineHtml()));
        box.addEventListener('click', e => {
          const btn = e.target.closest('[data-del]');
          if (!btn) return;
          if ($$('[data-line]', box).length <= 1) return toast('至少保留一个 PIN NO', 'error');
          btn.closest('[data-line]').remove();
        });
      },
      collect: root => ({ items: $$('[data-line]', root).map(line => ({
        pin_no: $('[data-row-key="pin_no"]', line).value,
        pin_needle_no: $('[data-row-key="pin_needle_no"]', line).value.trim(),
        quantity: Number($('[data-row-key="quantity"]', line).value),
        reason: $('[data-row-key="reason"]', line).value.trim(),
      })) }),
      validate: data => {
        if (!data.items.length) return '请至少添加一个 PIN NO';
        const seen = new Set();
        for (const it of data.items) {
          if (!it.pin_no) return '每行的 PIN NO 必填';
          if (!(Number(it.quantity) > 0)) return '每行的更换数量必须大于 0';
          if (seen.has(it.pin_no)) return `PIN NO ${it.pin_no} 重复，请合并数量`;
          seen.add(it.pin_no);
        }
        return '';
      },
      onSubmit: data => api('/api/orders/batch', { method: 'POST', body: data }),
    });
  }

  async function openBatchComplete(r) {
    const d = await api('/api/orders?' + qs({ batch_no: r.batch_no, size: 1000 }));
    const lines = d.items.map(x => `${x.pin_no} × ${x.quantity}（${label(x.status)}）`).join('、');
    openForm({ title: `完成整批 · ${r.batch_no}`, fields: [
      { key: '_pins', label: '本批 PIN 型号', type: 'static', value: lines, full: true },
      { key: '_seal', label: '封条使用', type: 'static', value: '整批共用 1 张封条，自动生成 1 条封条使用记录', full: true },
      { key: 'qc_owner', label: 'QC 担当者', type: 'select', options: peopleOptions('qc_owners'), value: r.qc_owner },
      { key: 'finish_date', label: '完成日期', type: 'date', value: today() },
      { key: 'remark', label: '完成备注', full: true },
    ], onSubmit: data => api('/api/orders/batch-complete', { method: 'POST',
      body: { batch_no: r.batch_no, qc_owner: data.qc_owner, finish_date: data.finish_date,
        remark: data.remark, seal_qty: 1 } }) });
  }

  /* ---------------- 视图：更换工单 ---------------- */
  async function viewOrders(el) {
    const f = state.filters.orders || {};
    const d = await api('/api/orders?' + qs({ ...f, page: state.page, size: state.size }));
    el.innerHTML = `
      <div class="card"><div class="card-head"><h2>PIN 更换工单</h2><span class="spacer"></span>
        <button class="btn btn-primary btn-sm" id="o-add" data-write>新建工单</button>
        <button class="btn btn-sm" id="o-export">导出明细</button></div>
        <div class="toolbar">
          <div class="field"><span>PIN NO</span><input id="o-pin" value="${esc(f.pin_no || '')}"></div>
          <div class="field"><span>HOLDER NO</span><input id="o-holder" value="${esc(f.holder_no || '')}"></div>
          <div class="field"><span>组别</span><select id="o-group"><option value="">全部</option>
            ${groupOptions().map(g => `<option value="${esc(g)}" ${f.team_group === g ? 'selected' : ''}>${esc(g)}</option>`).join('')}</select></div>
          <div class="field"><span>状态</span><select id="o-status"><option value="">全部</option>
            ${['PENDING', 'DONE', 'CANCELLED'].map(s => `<option value="${s}" ${f.status === s ? 'selected' : ''}>${esc(label(s))}</option>`).join('')}</select></div>
          <div class="field"><span>起始日期</span><input type="date" id="o-from" value="${esc(f.date_from || '')}"></div>
          <div class="field"><span>结束日期</span><input type="date" id="o-to" value="${esc(f.date_to || '')}"></div>
          <button class="btn btn-primary" id="o-search">查询</button></div>
        <div id="o-table"></div><div id="o-pager"></div></div>`;
    // 工单号/批次号是长串（WO-20261111-0002），compact 列窄显示+悬停看全串，
    // 把宽度让给后面的车种/盒子名等业务列；操作列插在「创建人」之前。
    mountTable($('#o-table', el), [
      { key: 'order_no', label: '工单编号', compact: true,
        format: v => `<span class="id-text" title="${esc(v || '')}">${esc(v || '-')}</span>` },
      { key: 'batch_no', label: '批次号', compact: true,
        format: v => `<span class="id-text" title="${esc(v || '')}">${esc(v || '-')}</span>` },
      { key: 'order_date', label: '日期' },
      { key: 'team_group', label: '组别' }, { key: 'car_model', label: '车种' },
      { key: 'holder_no', label: 'HOLDER NO' }, { key: 'box_name', label: '盒子名' },
      { key: 'pin_no', label: 'PIN NO' }, { key: 'pin_needle_no', label: 'PIN针 NO' },
      { key: 'quantity', label: '数量', num: true },
      { key: 'reason', label: '更换原因' }, { key: 'tech_owner', label: '生产技术' },
      { key: 'qc_owner', label: 'QC担当' }, { key: 'status', label: '状态', format: v => badge(v) },
      { key: 'created_by', label: '创建人' }, { key: 'created_at', label: '创建时间' },
      { key: 'finished_at', label: '完成时间' },
    ], d.items, { actionsBefore: 'created_by', actions: [
      { label: '完成', cls: 'btn-primary', onClick: r => {
        if (r.status !== 'PENDING') { toast('该工单不是待处理状态', 'error'); return; }
        if (r.batch_no) { openBatchComplete(r).catch(e => toast(e.message, 'error')); return; }
        openForm({ title: `完成工单 · ${r.order_no}`, fields: [
        { key: 'qc_owner', label: 'QC 担当者', type: 'select', options: peopleOptions('qc_owners'), value: r.qc_owner },
        { key: 'seal_qty', label: '使用封条数', type: 'number', value: 1, required: true },
        { key: 'finish_date', label: '完成日期', type: 'date', value: today() },
        { key: 'remark', label: '完成备注', full: true }],
        onSubmit: data => api(`/api/orders/${r.order_id}/complete`, { method: 'POST', body: data }) });
      } },
      { label: '附件', onClick: r => openForm({ title: `上传工单附件 · ${r.order_no}`, fields: [
        { key: 'file', label: '文件（照片/文档）', type: 'file', full: true, required: true }],
        submitText: '上传',
        onSubmit: data => api('/api/attachments/upload', { method: 'POST',
          body: toFormData({ ...data, related_type: 'ORDER', related_id: r.order_id }) }) }) },
      { label: '取消', cls: 'btn-danger', onClick: r => openConfirm('取消工单', `确认取消 ${r.order_no}？`,
        () => api(`/api/orders/${r.order_id}`, { method: 'PUT', body: { status: 'CANCELLED' } })) },
    ] });
    mountPager($('#o-pager', el), d.total, d.page, d.size, p => { state.page = p; render(); });
    $('#o-search', el).addEventListener('click', () => {
      state.filters.orders = { pin_no: $('#o-pin', el).value.trim(), holder_no: $('#o-holder', el).value.trim(),
        team_group: $('#o-group', el).value, status: $('#o-status', el).value,
        date_from: $('#o-from', el).value, date_to: $('#o-to', el).value };
      state.page = 1; render();
    });
    $('#o-export', el).addEventListener('click', () => download('/api/export/report?type=replacement_monthly&format=xlsx',
      '更换工单明细.xlsx').catch(e => toast(e.message, 'error')));
    // 一次开盒可添加多个 PIN NO；整批完成后只使用 1 张封条
    $('#o-add', el).addEventListener('click', openOrderBatchForm);
  }

  /* ---------------- 视图：历史追溯 ---------------- */
  async function viewHistory(el) {
    const f = state.filters.history || {};
    const d = await api('/api/history?' + qs({ ...f, page: state.page, size: state.size }));
    el.innerHTML = `
      <div class="card"><div class="card-head"><h2>历史更换记录追溯</h2><span class="spacer"></span>
        <button class="btn btn-sm" id="h-export">导出结果集</button></div>
        <div class="toolbar">
          <div class="field"><span>PIN NO</span><input id="h-pin" value="${esc(f.pin_no || '')}"></div>
          <div class="field"><span>HOLDER NO</span><input id="h-holder" value="${esc(f.holder_no || '')}"></div>
          <div class="field"><span>组别</span><select id="h-group"><option value="">全部</option>
            ${groupOptions().map(g => `<option value="${esc(g)}" ${f.team_group === g ? 'selected' : ''}>${esc(g)}</option>`).join('')}</select></div>
          <div class="field"><span>担当者</span><input id="h-person" value="${esc(f.person || '')}"></div>
          <div class="field"><span>起始日期</span><input type="date" id="h-from" value="${esc(f.date_from || '')}"></div>
          <div class="field"><span>结束日期</span><input type="date" id="h-to" value="${esc(f.date_to || '')}"></div>
          <div class="field"><span>记录来源</span><select id="h-source"><option value="">全部</option>
            ${['ORDER', 'TX', 'SEAL'].map(s => `<option value="${s}" ${f.source === s ? 'selected' : ''}>${esc(label(s))}</option>`).join('')}</select></div>
          <button class="btn btn-primary" id="h-search">组合查询</button></div>
        <div id="h-table"></div><div id="h-pager"></div></div>`;
    mountTable($('#h-table', el), [
      { key: 'record_type', label: '记录类型', format: v => badge(v) }, { key: 'rec_date', label: '日期' },
      { key: 'pin_no', label: 'PIN NO' }, { key: 'holder_no', label: 'HOLDER NO' },
      { key: 'team_group', label: '组别' }, { key: 'car_model', label: '车种' },
      { key: 'box_name', label: '盒子名' }, { key: 'person', label: '担当者' },
      { key: 'qty', label: '数量', num: true }, { key: 'reason', label: '原因 / 备注' },
      { key: 'status', label: '状态', format: v => badge(v) }, { key: 'detail', label: '关联明细' },
    ], d.items);
    mountPager($('#h-pager', el), d.total, d.page, d.size, p => { state.page = p; render(); });
    $('#h-search', el).addEventListener('click', () => {
      state.filters.history = { pin_no: $('#h-pin', el).value.trim(), holder_no: $('#h-holder', el).value.trim(),
        team_group: $('#h-group', el).value, person: $('#h-person', el).value.trim(),
        date_from: $('#h-from', el).value, date_to: $('#h-to', el).value, source: $('#h-source', el).value };
      state.page = 1; render();
    });
    $('#h-export', el).addEventListener('click', () => download('/api/export/query', '历史追溯.xlsx', {
      method: 'POST', body: { entity: 'history', format: 'xlsx', filters: { ...state.filters.history, size: 1000 } },
    }).catch(e => toast(e.message, 'error')));
  }

  /* ---------------- 视图：封条管理 ---------------- */
  async function viewSeals(el) {
    const [stock, rec, tx] = await Promise.all([
      api('/api/seals/stock'), api('/api/seals/records?size=1000'), api('/api/seals/transactions?size=200'),
    ]);
    const low = stock.current_qty < stock.safety_stock;
    el.innerHTML = `
      <div class="card"><div class="card-head"><h2>封条库存</h2><span class="spacer"></span>
        <button class="btn btn-primary btn-sm" id="s-in" data-write>封条入库</button>
        <button class="btn btn-sm" id="s-safety" data-write>设置安全阈值</button></div>
        <div class="kpi-grid" style="grid-template-columns:repeat(3,minmax(0,1fr))">
          <div class="kpi"><div class="label">当前库存</div><div class="value">${stock.current_qty}<span class="unit">张</span></div></div>
          <div class="kpi"><div class="label">安全在库</div><div class="value">${stock.safety_stock}<span class="unit">张</span></div></div>
          <div class="kpi ${low ? 'warn' : ''}"><div class="label">状态</div>
            <div class="value" style="font-size:20px">${low ? '低于阈值' : '正常'}</div></div></div>
        <p class="hint">工单确认完成后自动生成封条使用记录并扣减库存；库存不足时工单完成会被回滚，先做封条入库。</p></div>
      <div class="card"><div class="card-head"><h3>封条使用记录</h3><span class="spacer"></span>
        <button class="btn btn-primary btn-sm" id="s-manual" data-write>手动补录</button>
        <button class="btn btn-sm" id="s-export">导出月报</button></div><div id="s-table"></div></div>
      <div class="card"><div class="card-head"><h3>封条出入库流水</h3></div><div id="st-table"></div></div>`;
    mountTable($('#s-table', el), [
      { key: 'record_id', label: 'ID', num: true }, { key: 'use_date', label: '日期' },
      { key: 'team_group', label: '组别' }, { key: 'car_model', label: '车种' },
      { key: 'holder_no', label: 'HOLDER NO' }, { key: 'box_name', label: '盒子名' },
      { key: 'pin_no', label: 'PIN NO' }, { key: 'order_no', label: '关联工单' },
      { key: 'reason', label: '使用原因' }, { key: 'tech_owner', label: '生产技术' },
      { key: 'qc_owner', label: 'QC担当' }, { key: 'seal_qty', label: '封条数', num: true },
      { key: 'source', label: '来源', format: v => badge(v) },
      { key: 'operator', label: '操作人' }, { key: 'created_at', label: '记录时间' },
    ], rec.items);
    mountTable($('#st-table', el), [
      { key: 'tx_id', label: 'ID', num: true }, { key: 'tx_time', label: '时间' },
      { key: 'change_type', label: '类型', format: v => badge(v) },
      { key: 'quantity', label: '数量', num: true }, { key: 'balance_after', label: '结余', num: true },
      { key: 'related_order_id', label: '关联工单' }, { key: 'operator', label: '操作人' }, { key: 'note', label: '备注' },
    ], tx.items);
    $('#s-in', el).addEventListener('click', () => openForm({ title: '封条入库 / 领用', fields: [
      sel('change_type', '类型', [{ value: 'IN', label: '入库' }, { value: 'OUT', label: '领用出库' }, { value: 'ADJUST', label: '盘点调整' }], { value: 'IN' }),
      { key: 'quantity', label: '数量 / 盘点后张数', type: 'number', value: 1, required: true },
      { key: '_operator', label: '操作人', type: 'static', value: `${state.user.name}（按登录账号自动记录，无需填写）` },
      { key: 'note', label: '备注', full: true },
    ], onSubmit: data => api('/api/seals/transactions', { method: 'POST', body: data }) }));
    $('#s-safety', el).addEventListener('click', () => openForm({ title: '封条安全阈值', fields: [
      { key: 'safety_stock', label: '安全在库（张）', type: 'number', value: stock.safety_stock, required: true }],
      onSubmit: data => api('/api/seals/stock', { method: 'PUT', body: data }) }));
    $('#s-manual', el).addEventListener('click', () => openForm({ title: '补录封条使用记录', wide: true, fields: [
      { key: 'use_date', label: '日期', type: 'date', value: today(), required: true },
      combo('team_group', '组别', groupOptions()),
      combo('holder_no', 'HOLDER NO', masterValues('HOLDER_NO'), { placeholder: '选择或输入 HOLDER NO' }),
      combo('box_name', '盒子名', masterValues('BOX_NAME'), { placeholder: '选择或输入盒子名' }),
      combo('car_model', '车种', masterValues('CAR_MODEL'), { placeholder: '选择或输入车种' }),
      { key: 'seal_qty', label: '使用张数', type: 'number', value: 1, required: true },
      sel('tech_owner', '生产技术', peopleOptions('tech_owners')),
      sel('qc_owner', 'QC 担当者', peopleOptions('qc_owners')),
      combo('reason', '使用原因', masterValues('REASON'), { full: true, placeholder: '选择或输入使用原因' }),
      { key: 'deduct_stock', label: '同时扣减封条库存', type: 'checkbox', value: true, checkLabel: '扣减库存', full: true },
    ], onSubmit: data => api('/api/seals/records', { method: 'POST', body: data }) }));
    $('#s-export', el).addEventListener('click', () => download('/api/export/report?type=seal_monthly&format=xlsx',
      '封条使用月报.xlsx').catch(e => toast(e.message, 'error')));
  }

  /* ---------------- 视图：报表中心 ---------------- */
  async function viewReports(el) {
    const types = state.options.report_types || {};
    const periods = state.options.periods || {};
    const q = qs({ type: state.reportType, period: state.reportPeriod, date: state.reportDate || today(),
      top_n: state.reportTopN || 20 });
    const d = await api('/api/reports?' + q);
    el.innerHTML = `
      <div class="card"><div class="toolbar">
        <div class="field"><span>报表类型</span><select id="r-type">${Object.entries(types)
          .map(([v, l]) => `<option value="${v}" ${v === state.reportType ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></div>
        <div class="field"><span>统计周期</span><select id="r-period">${Object.entries(periods)
          .map(([v, l]) => `<option value="${v}" ${v === state.reportPeriod ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></div>
        <div class="field"><span>基准日期</span><input type="date" id="r-date" value="${esc(state.reportDate || today())}"></div>
        <div class="field"><span>TOP N</span><input type="number" id="r-top" min="1" value="${state.reportTopN || 20}"></div>
        <button class="btn btn-primary" id="r-run">生成报表</button>
        <button class="btn" id="r-xlsx">导出 Excel</button>
        <button class="btn" id="r-csv">导出 CSV</button></div>
        <p class="hint">${esc(d.title)} · ${esc(d.period_label)} · 生成时间 ${esc(d.generated_at)}</p>
        <div class="kpi-grid" style="grid-template-columns:repeat(${Math.min(5, Math.max(1, d.summary.length))},minmax(0,1fr))">
          ${d.summary.map(s => `<div class="kpi"><div class="label">${esc(s.label)}</div>
            <div class="value" style="font-size:19px">${esc(s.value)}</div></div>`).join('')}</div>
      </div>
      <div class="card"><div class="card-head"><h3>${esc(d.title)} 明细</h3><span class="spacer"></span>
        <span class="card-sub">${d.rows.length} 行</span></div><div id="r-table"></div></div>
      ${d.sheets.length ? `<div class="card"><div class="card-head"><h3>附页（导出 Excel 时为独立 Sheet）</h3></div>
        ${d.sheets.map((s, i) => `<h4 style="font-size:13px;margin:12px 0 6px">${esc(s.title)}</h4><div id="r-sheet-${i}"></div>`).join('')}</div>` : ''}`;
    // 报表主表与附页都走同一套列定义，状态/类型/来源列显示中文记录
    const cols = reportCols(d.columns);
    mountTable($('#r-table', el), cols, d.rows, { rowClass: r => r.alert || ['LOW', 'CRITICAL'].includes(r.status) ? 'row-alert' : '' });
    d.sheets.forEach((s, i) => mountTable($(`#r-sheet-${i}`, el), reportCols(s.columns), s.rows));
    const buildUrl = (format) => '/api/export/report?' + qs({ type: state.reportType,
      period: state.reportPeriod, date: state.reportDate || today(), top_n: state.reportTopN || 20, format });
    $('#r-run', el).addEventListener('click', () => {
      state.reportType = $('#r-type', el).value; state.reportPeriod = $('#r-period', el).value;
      state.reportDate = $('#r-date', el).value; state.reportTopN = Number($('#r-top', el).value) || 20;
      render();
    });
    $('#r-xlsx', el).addEventListener('click', () => download(buildUrl('xlsx'), d.title + '.xlsx').catch(e => toast(e.message, 'error')));
    $('#r-csv', el).addEventListener('click', () => download(buildUrl('csv'), d.title + '.csv').catch(e => toast(e.message, 'error')));
  }

  /* ---------------- 视图：导出与备份 ---------------- */
  async function viewExports(el) {
    const entities = state.options.export_entities || [];
    const types = state.options.report_types || {};
    el.innerHTML = `
      <div class="grid grid-2">
        <div class="card"><div class="card-head"><h3>自定义数据导出</h3></div>
          <p class="hint">按查询条件筛选结果集，导出 Excel / CSV，表头与系统列定义一致。</p>
          <div class="field"><span>数据实体</span><select id="e-entity">${entities.map(v =>
            `<option value="${v}">${esc(label(v))}</option>`).join('')}</select></div>
          <div class="field"><span>格式</span><select id="e-format"><option value="xlsx">Excel (.xlsx)</option>
            <option value="csv">CSV (.csv, 带 BOM)</option></select></div>
          <div class="field"><span>筛选条件（JSON，可留空）</span><textarea id="e-filters" placeholder='{"pin_no":"S105A5-1.0","date_from":"2026-11-01","size":1000}'></textarea></div>
          <button class="btn btn-primary" id="e-run">下载结果集</button></div>
        <div class="card"><div class="card-head"><h3>数据库备份（整库文件）</h3></div>
          <p class="hint">直接导出 SQLite 数据库文件（.sqlite3）：全部表、索引与数据的一致性快照，含账号、权限、维护数据与操作日志。恢复时把该文件原样还原，不需要逐表回灌。</p>
          <div class="field"><span>格式</span><select id="e-backup-format">
            <option value="db">数据库文件 (.sqlite3)</option>
            <option value="json">JSON（按表导出）</option>
            <option value="sql">SQL 备份脚本</option></select></div>
          <div class="field"><span>起始日期</span><input type="date" id="e-from" disabled></div>
          <div class="field"><span>结束日期</span><input type="date" id="e-to" disabled></div>
          <button class="btn btn-primary" id="e-backup">下载备份</button>
          <div class="divider"></div>
          <p class="hint" id="e-backup-note">数据库文件为整库快照，不按日期裁剪。</p></div>
      </div>
      <div class="card"><div class="card-head"><h3>备份还原</h3></div>
        <p class="hint">选择导出的 .sqlite3 文件即可整库还原：当前库全部数据被备份文件完整替换（含账号与权限），系统自动留一份还原点；也可回灌旧版 JSON 备份。上传/还原带进度条，操作人与时间记入日志管理。</p>
        <div class="file-row">
          <input type="file" id="ib-file" accept=".sqlite3,.sqlite,.db,.json">
          <select id="ib-mode">
            <option value="merge">合并导入（按主键覆盖）</option>
            <option value="replace">覆盖导入（清空后恢复）</option>
          </select>
          <button class="btn btn-primary" id="ib-run">开始还原</button>
        </div>
        <div id="ib-result" class="hint"></div></div>
      <div class="card"><div class="card-head"><h3>标准报表一键导出</h3></div>
        <div class="toolbar">
          <div class="field"><span>报表</span><select id="e-report">${Object.entries(types)
            .map(([v, l]) => `<option value="${v}">${esc(l)}</option>`).join('')}</select></div>
          <div class="field"><span>周期</span><select id="e-period">${Object.entries(state.options.periods || {})
            .map(([v, l]) => `<option value="${v}" ${v === 'month' ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></div>
          <div class="field"><span>日期</span><input type="date" id="e-date" value="${today()}"></div>
          <button class="btn btn-primary" id="e-report-xlsx">Excel</button>
          <button class="btn" id="e-report-csv">CSV</button></div>
        <ul class="list-plain">
          <li>Excel 保留标题行、表头配色、冻结窗格、自动筛选、列宽与低库存红色标记</li>
          <li>多附页报表（驾驶舱）会生成 TOP10 / 班组频率 / 消耗趋势 / 低库存等独立 Sheet</li>
          <li>CSV 使用 UTF-8 BOM，Excel 直接打开中文不乱码</li>
        </ul></div>`;
    $('#e-run', el).addEventListener('click', () => {
      let filters = {};
      const raw = $('#e-filters', el).value.trim();
      if (raw) { try { filters = JSON.parse(raw); } catch (_e) { return toast('筛选条件不是合法 JSON', 'error'); } }
      const format = $('#e-format', el).value;
      download('/api/export/query', '自定义导出.' + format, { method: 'POST',
        body: { entity: $('#e-entity', el).value, format, filters } }).catch(e => toast(e.message, 'error'));
    });
    const syncBackupFormat = () => {
      const isDb = $('#e-backup-format', el).value === 'db';
      $('#e-from', el).disabled = isDb;
      $('#e-to', el).disabled = isDb;
      $('#e-backup-note', el).textContent = isDb
        ? '数据库文件为整库快照，不按日期裁剪。'
        : '未指定日期时导出全库；配置类小表始终全量导出。';
    };
    $('#e-backup-format', el).addEventListener('change', syncBackupFormat);
    syncBackupFormat();
    $('#e-backup', el).addEventListener('click', () => {
      const fmt = $('#e-backup-format', el).value;
      download('/api/export/backup?' + qs({ format: fmt, from: $('#e-from', el).value, to: $('#e-to', el).value }),
        fmt === 'db' ? 'pin_inventory.sqlite3' : 'pin_backup.' + fmt).catch(e => toast(e.message, 'error'));
    });
    const syncImportMode = () => {
      const f = $('#ib-file', el).files[0];
      const isDb = !!f && /\.(sqlite3|sqlite|db)$/i.test(f.name);
      $('#ib-mode', el).disabled = isDb;
      $('#ib-mode', el).title = isDb ? '数据库文件为整库覆盖还原，无需选择模式' : '';
      return isDb;
    };
    $('#ib-file', el).addEventListener('change', syncImportMode);
    $('#ib-run', el).addEventListener('click', async () => {
      const file = $('#ib-file', el).files[0];
      const result = $('#ib-result', el);
      if (!file) { result.textContent = '请先选择 .sqlite3 数据库文件或 .json 备份文件'; return; }
      const isDb = /\.(sqlite3|sqlite|db)$/i.test(file.name);
      if (!isDb && !/\.json$/i.test(file.name)) {
        result.textContent = '仅支持 .sqlite3/.sqlite/.db 数据库文件或 .json 旧版备份'; return;
      }
      const mode = $('#ib-mode', el).value;
      if (isDb) {
        if (!confirm('整库还原会用该数据库文件完全替换当前库的全部数据（含账号与权限），确认继续？')) return;
      } else if (mode === 'replace' && !confirm('覆盖导入会先清空当前库的全部业务数据再恢复备份，确认继续？')) return;
      const fd = new FormData();
      fd.append('file', file);
      fd.append('mode', isDb ? 'database' : mode);
      const btn = $('#ib-run', el);
      btn.disabled = true;
      try {
        const d = await upload('/api/import/backup', fd, isDb ? '整库还原' : '备份上传');
        if (d.mode === 'database') {
          result.textContent = `整库还原完成：${d.tables} 张表，来源 ${d.source}；还原点 ${d.restore_point}；`
            + `操作人 ${d.operator}，时间 ${d.restored_at}`;
          toast('数据库已还原', 'ok');
          // 账号/权限随备份一起换掉：立刻重拉权限并刷新侧栏
          try { await loadOptions(); applyNavPerm(); } catch (_e) { /* 页面刷新后自动生效 */ }
        } else {
          const tbl = Object.entries(d.tables || {}).filter(([, n]) => n > 0)
            .map(([t, n]) => `${t}:${n}`).join('、') || '无';
          result.textContent = `导入完成（${d.mode === 'merge' ? '合并' : '覆盖'}）：共写入 ${d.inserted} 行 [${tbl}]`
            + (d.skipped_tables && d.skipped_tables.length ? `；跳过表: ${d.skipped_tables.join(',')}` : '');
          toast('备份导入成功', 'ok');
        }
      } catch (e) {
        result.textContent = '还原失败: ' + e.message;
        toast(e.message, 'error');
      } finally { btn.disabled = false; }
    });
    const reportUrl = (format) => '/api/export/report?' + qs({ type: $('#e-report', el).value,
      period: $('#e-period', el).value, date: $('#e-date', el).value, format });
    $('#e-report-xlsx', el).addEventListener('click', () => download(reportUrl('xlsx'), '报表.xlsx').catch(e => toast(e.message, 'error')));
    $('#e-report-csv', el).addEventListener('click', () => download(reportUrl('csv'), '报表.csv').catch(e => toast(e.message, 'error')));
  }

  /* ---------------- 视图：附件 ---------------- */
  async function viewAttachments(el) {
    const f = state.filters.att || {};
    const d = await api('/api/attachments?' + qs(f));
    el.innerHTML = `
      <div class="card"><div class="card-head"><h2>附件上传与关联</h2><span class="spacer"></span>
        <button class="btn btn-primary btn-sm" id="a-upload">上传附件</button></div>
        <div class="toolbar">
          <div class="field"><span>关联对象</span><select id="a-type"><option value="">全部</option>
            ${['ORDER', 'PIN', 'SEAL'].map(v => `<option value="${v}" ${f.related_type === v ? 'selected' : ''}>${esc(label(v))}</option>`).join('')}</select></div>
          <div class="field"><span>关联ID / PIN NO</span><input id="a-id" value="${esc(f.related_id || '')}"></div>
          <button class="btn btn-primary" id="a-search">查询</button></div>
        <div id="a-table"></div></div>`;
    mountTable($('#a-table', el), [
      { key: 'file_id', label: 'ID', num: true }, { key: 'original_name', label: '文件名' },
      { key: 'related_type', label: '关联对象', format: v => badge(v) },
      { key: 'related_id', label: '关联ID' }, { key: 'size', label: '大小(字节)', num: true },
      { key: 'mime', label: '类型' }, { key: 'uploader', label: '上传人' }, { key: 'uploaded_at', label: '上传时间' },
    ], d.items, { actions: [
      { label: '下载', cls: 'btn-primary', onClick: r => download(`/api/attachments/${r.file_id}/download`, r.original_name) },
      { label: '在线查看', onClick: r => window.open(`/api/attachments/${r.file_id}/download?inline=1`, '_blank') },
    ] });
    $('#a-search', el).addEventListener('click', () => {
      state.filters.att = { related_type: $('#a-type', el).value, related_id: $('#a-id', el).value.trim() };
      render();
    });
    $('#a-upload', el).addEventListener('click', () => openForm({ title: '上传附件', fields: [
      sel('related_type', '关联对象', [{ value: 'ORDER', label: '更换工单' }, { value: 'PIN', label: 'PIN 型号' }, { value: 'SEAL', label: '封条记录' }], { value: 'ORDER' }),
      { key: 'related_id', label: '关联ID（工单ID / PIN NO / 封条记录ID）', required: true },
      { key: 'file', label: '选择文件', type: 'file', full: true, required: true },
    ], submitText: '上传', onSubmit: data => api('/api/attachments/upload', { method: 'POST', body: toFormData(data) }) }));
  }

  /* ---------------- 视图：日志管理 ---------------- */
  async function viewLogs(el) {
    const f = state.filters.logs || {};
    const d = await api('/api/logs?' + qs({ ...f, page: state.page, size: state.size }));
    const isAdmin = state.user.role === 'admin';
    el.innerHTML = `
      <div class="card"><div class="card-head"><h2>操作日志</h2><span class="spacer"></span>
        <button class="btn btn-sm" id="lg-export">导出日志</button>
        ${isAdmin ? `<button class="btn btn-danger btn-sm" id="lg-clear">清理日志</button>` : ''}</div>
        <p class="hint">系统自动记录所有写操作（新增 / 修改 / 删除 / 登录 / 导入），含操作人、时间、接口与结果状态码；登录失败也会留痕。</p>
        <div class="toolbar">
          <div class="field"><span>操作人</span><input id="lg-op" value="${esc(f.operator || '')}" placeholder="姓名关键字"></div>
          <div class="field"><span>模块</span><select id="lg-module"><option value="">全部</option>
            ${['auth', 'pins', 'personnel', 'inventory', 'orders', 'seals', 'master', 'configs', 'import', 'export', 'attachments', 'update']
              .map(v => `<option value="${v}" ${f.module === v ? 'selected' : ''}>${esc(label(v))}</option>`).join('')}</select></div>
          <div class="field"><span>动作</span><select id="lg-method"><option value="">全部</option>
            ${['POST', 'PUT', 'DELETE'].map(v => `<option value="${v}" ${f.method === v ? 'selected' : ''}>${esc(label(v))}</option>`).join('')}</select></div>
          <div class="field"><span>起始日期</span><input type="date" id="lg-from" value="${esc(f.date_from || '')}"></div>
          <div class="field"><span>结束日期</span><input type="date" id="lg-to" value="${esc(f.date_to || '')}"></div>
          <div class="field grow"><span>关键字（接口 / 对象 / 明细）</span><input id="lg-key" value="${esc(f.keyword || '')}"></div>
          <button class="btn btn-primary" id="lg-search">查询</button></div>
        <div id="lg-table"></div><div id="lg-pager"></div></div>`;
    mountTable($('#lg-table', el), [
      { key: 'log_id', label: '日志ID', num: true },
      { key: 'created_at', label: '操作时间' },
      { key: 'operator', label: '操作人' },
      { key: 'module', label: '模块', format: v => esc(label(v)) },
      { key: 'method', label: '动作', format: v => badge(v) },
      { key: 'path', label: '接口' },
      { key: 'target', label: '对象' },
      { key: 'status_code', label: '结果', num: true,
        format: v => `<span class="badge ${v < 400 ? 'badge-ok' : 'badge-critical'}">${v}</span>` },
      { key: 'ip', label: 'IP' },
      { key: 'detail', label: '操作明细' },
    ], d.items);
    mountPager($('#lg-pager', el), d.total, d.page, d.size, p => { state.page = p; render(); });
    $('#lg-search', el).addEventListener('click', () => {
      state.filters.logs = { operator: $('#lg-op', el).value.trim(), module: $('#lg-module', el).value,
        method: $('#lg-method', el).value, date_from: $('#lg-from', el).value,
        date_to: $('#lg-to', el).value, keyword: $('#lg-key', el).value.trim() };
      state.page = 1; render();
    });
    $('#lg-export', el).addEventListener('click', () => download('/api/export/query', '操作日志.xlsx',
      { method: 'POST', body: { entity: 'logs', format: 'xlsx', filters: { ...state.filters.logs, size: 5000 } } })
      .catch(e => toast(e.message, 'error')));
    const clearBtn = $('#lg-clear', el);
    if (clearBtn) clearBtn.addEventListener('click', () => openForm({
      title: '清理操作日志', fields: [
        { key: 'before', label: '清理该日期（含）之前的日志', type: 'date' },
        { key: '_tip', label: '', type: 'static', full: true,
          value: '日期留空则清空全部日志；此操作不可恢复，请确认。' },
      ], submitText: '清理',
      onSubmit: data => api('/api/logs', { method: 'DELETE', body: { before: data.before } }),
    }));
  }

  /* ---------------- 视图：主数据维护 ---------------- */
  async function viewMaster(el) {
    const f = state.filters.master || { dict_type: '', status: '', keyword: '' };
    const q = qs({ dict_type: f.dict_type, status: f.status, keyword: f.keyword, size: 1000 });
    const [d, pend] = await Promise.all([api('/api/master?' + q), api('/api/master/pending')]);
    // 类型按钮上的计数用全量（不带筛选）统计，避免筛选后数字跳动
    const all = f.dict_type || f.status || f.keyword ? await api('/api/master?size=1000') : d;
    const count = {};
    all.items.forEach(r => { count[r.dict_type] = (count[r.dict_type] || 0) + 1; });
    const types = d.types || [];
    const isAdmin = state.user.role === 'admin';

    el.innerHTML = `
      <div class="card"><div class="card-head"><h2>主数据维护</h2><span class="spacer"></span>
        <button class="btn btn-primary btn-sm" id="m-add">新增维护数据</button>
        ${isAdmin ? '<button class="btn btn-sm" id="m-backfill">从历史单据回填</button>' : ''}</div>
        <p class="hint">这里就是工单表单里 HOLDER NO / 盒子名 / 车种 / 更换原因 的取值来源。
          <b>组别不在这里维护</b>——它统一取「基础数据管理 → 人员与组别」中类别为生产组别的记录，
          两处是同一份数据，本页「组别」分组仅保留历史记录。
          表单可以手录新值，保存前会让录入人二次确认；确认后新值自动进入对应档案，
          未确认就写入单据的会以「待核实」留在这里，由管理员核对。</p>
        <div class="master-tabs">
          <button data-type="" class="${f.dict_type ? '' : 'active'}">全部<span class="n">${all.total}</span></button>
          ${types.map(t => `<button data-type="${esc(t.value)}" class="${f.dict_type === t.value ? 'active' : ''}">
            ${esc(t.label)}<span class="n">${count[t.value] || 0}</span></button>`).join('')}
        </div>
        ${pend.total ? `<div class="pending-banner">
          <span>有 <b>${pend.total}</b> 条待核实数据（表单里录过、尚未确认）</span><span class="spacer"></span>
          <button class="btn btn-sm btn-primary" id="m-verify-all">全部核实</button></div>` : ''}
        <div class="toolbar">
          <div class="field grow"><span>搜索值 / 备注</span><input id="m-key" value="${esc(f.keyword || '')}" placeholder="如 H-01"></div>
          <div class="field"><span>状态</span><select id="m-status">
            ${[['', '全部（不含已停用）'], ['ACTIVE', '已生效'], ['PENDING', '待核实'], ['ARCHIVED', '已停用']]
              .map(([v, l]) => `<option value="${v}" ${f.status === v ? 'selected' : ''}>${l}</option>`).join('')}
          </select></div>
          <button class="btn btn-primary" id="m-search">查询</button></div>
        <div id="m-table"></div></div>`;

    mountTable($('#m-table', el), [
      { key: 'type_label', label: '类型' },
      { key: 'dict_value', label: '值' },
      { key: 'status_label', label: '状态', format: (v, r) =>
        `<span class="badge ${r.status === 'ACTIVE' ? 'badge-ok' : r.status === 'PENDING' ? 'badge-low' : 'badge-gray'}">${esc(v)}</span>` },
      { key: 'source_label', label: '来源' },
      { key: 'usage_count', label: '使用次数', num: true },
      { key: 'remark', label: '备注' },
      { key: 'created_by', label: '录入人' }, { key: 'created_at', label: '录入时间' },
      { key: 'confirmed_by', label: '核对人' }, { key: 'confirmed_at', label: '核对时间' },
    ], d.items, {
      rowClass: r => (r.status === 'PENDING' ? 'row-pending' : ''),
      actions: [
        { label: '核实', cls: 'btn-primary', onClick: r => {
          if (r.status !== 'PENDING') { toast('该记录不是待核实状态', 'error'); return; }
          api(`/api/master/${r.id}`, { method: 'PUT', body: { status: 'ACTIVE' } })
            .then(() => { toast('已核实并生效', 'ok'); return loadOptions(); })
            .then(render).catch(e => toast(e.message, 'error'));
        } },
        { label: '编辑', onClick: r => openForm({ title: `编辑维护数据 · ${r.dict_value}`, fields: [
          { key: '_type', label: '类型', type: 'static', value: r.type_label },
          { key: 'dict_value', label: '值', value: r.dict_value, required: true },
          { key: 'remark', label: '备注', full: true, value: r.remark },
        ], onSubmit: data => api(`/api/master/${r.id}`, { method: 'PUT', body: data }) }) },
        { label: '停用', cls: 'btn-danger', onClick: r => openConfirm('停用维护数据',
          `确认停用「${r.dict_value}」？停用后不再出现在下拉候选里，历史单据上的值保留。`,
          () => api(`/api/master/${r.id}`, { method: 'DELETE' })) },
      ],
    });

    $$('[data-type]', el).forEach(b => b.addEventListener('click', () => {
      state.filters.master = { ...f, dict_type: b.dataset.type };
      render();
    }));
    $('#m-search', el).addEventListener('click', () => {
      state.filters.master = { dict_type: f.dict_type, status: $('#m-status', el).value,
        keyword: $('#m-key', el).value.trim() };
      render();
    });
    $('#m-add', el).addEventListener('click', () => openForm({ title: '新增维护数据', fields: [
      { key: 'dict_type', label: '类型', type: 'select', required: true,
        options: types.map(t => ({ value: t.value, label: t.label })), value: f.dict_type || 'HOLDER_NO' },
      { key: 'dict_value', label: '值', required: true, placeholder: '如 H-01 / BOX-A / 车型X' },
      { key: 'remark', label: '备注', full: true },
    ], onSubmit: data => api('/api/master', { method: 'POST', body: data }) }));
    const backfill = $('#m-backfill', el);
    if (backfill) backfill.addEventListener('click', () => openConfirm('从历史单据回填',
      '把历史工单里出现过、但维护数据里还没有的 HOLDER NO / 盒子名 / 车种 / 组别 / 更换原因补进来，已维护的记录不受影响。',
      async () => {
        const r = await api('/api/master/backfill', { method: 'POST' });
        toast('回填完成：' + Object.entries(r.stats || {}).map(([k, v]) => `${MASTER_TYPE_ZH[k] || k} +${v}`).join('，'), 'ok');
        await loadOptions();
      }));
    const verifyAll = $('#m-verify-all', el);
    if (verifyAll) verifyAll.addEventListener('click', () => openConfirm('全部核实',
      `确认把 ${pend.total} 条待核实数据全部转为已生效？核对人记为 ${state.user.name}。`,
      async () => {
        await api('/api/master/confirm', { method: 'POST',
          body: { items: pend.items.map(r => ({ dict_type: r.dict_type, value: r.dict_value })) } });
        await loadOptions();
      }));
  }

  /* ---------------- 视图：权限管理（管理员） ---------------- */
  async function viewPermissions(el) {
    const d = await api('/api/permissions');
    const roles = d.roles || [];
    const tabs = d.tabs || [];
    const m = d.matrix || {};
    const locked = d.locked || {};
    el.innerHTML = `
      <div class="card"><div class="card-head"><h2>页签权限</h2><span class="spacer"></span>
        <button class="btn btn-sm" id="perm-none">全部清空</button>
        <button class="btn btn-sm" id="perm-all">全部勾选</button>
        <button class="btn btn-primary btn-sm" id="perm-save" data-write>保存</button></div>
        <p class="hint">勾选每个角色登录后能看到的页签；保存后对应账号刷新页面或重新登录即生效。
          管理员行的「权限管理 / 数据驾驶舱」锁定不可取消，防止把自己锁在外面。
          这里只管页签可见性，写权限仍由角色本身控制（QC 只能看，不能改）。</p>
        <div class="table-wrap">
          <table class="perm-table"><thead><tr><th class="perm-tab-col">页签</th>
            ${roles.map(r => `<th>${esc(r.label)}</th>`).join('')}</tr></thead>
            <tbody>${tabs.map(t => `<tr>
              <td class="perm-tab-col">${esc(t.label)}<span class="perm-key">${esc(t.value)}</span></td>
              ${roles.map(r => {
                const on = (m[r.value] || []).includes(t.value);
                const lock = (locked[r.value] || []).includes(t.value);
                return `<td><input type="checkbox" class="perm-box" data-role="${esc(r.value)}"
                  data-tab="${esc(t.value)}" ${on ? 'checked' : ''} ${lock ? 'disabled title="管理员必选"' : ''}></td>`;
              }).join('')}
            </tr>`).join('')}</tbody></table>
        </div></div>`;
    const boxes = () => $$('.perm-box', el);
    $('#perm-all', el).addEventListener('click', () => boxes().forEach(b => { if (!b.disabled) b.checked = true; }));
    $('#perm-none', el).addEventListener('click', () => boxes().forEach(b => { if (!b.disabled) b.checked = false; }));
    $('#perm-save', el).addEventListener('click', async () => {
      // 按角色聚合成 {role: [tab...]}，未勾选的自然缺席
      const body = {};
      roles.forEach(r => { body[r.value] = []; });
      boxes().forEach(b => { if (b.checked) body[b.dataset.role].push(b.dataset.tab); });
      try {
        await api('/api/permissions', { method: 'PUT', body });
        toast('权限已保存，相关账号刷新后生效', 'ok');
        await loadOptions();     // 自己的页签权限可能被改，重新拉一次
        applyNavPerm();
        await render();
      } catch (e) { toast(e.message, 'error'); }
    });
  }

  /* ---------------- 视图：针配置清单 ----------------
     按「车种 → HOLDER NO」登记每个 HOLDER 下使用的 PIN 型号与数量。
     同一组合重复登记按数量覆盖（后端 UPSERT），不产生重复行。 */
  function configLineHtml() {
    const opts = pinOptions().map(o => `<option value="${esc(o.value)}">${esc(o.label)}</option>`).join('');
    return `<div class="pin-line" data-cfg-line>
      <div class="field grow"><span>PIN NO <em class="req">*</em></span><select data-cfg-key="pin_no">${opts}</select></div>
      <div class="field"><span>使用数量 <em class="req">*</em></span><input type="number" data-cfg-key="quantity" min="1" step="1" value="1"></div>
      <button type="button" class="btn btn-sm btn-danger" data-cfg-del>删除</button>
    </div>`;
  }

  function openConfigForm() {
    const extraHtml = `<div class="pin-lines-head">
        <h4>本 HOLDER NO 使用的 PIN 明细 <em class="req">*</em></h4>
        <button type="button" class="btn btn-sm" id="cfg-add-pin">＋ 添加 PIN NO</button></div>
      <div id="cfg-lines">${configLineHtml()}</div>`;
    openForm({
      title: '登记针配置 · 车种 / HOLDER NO', wide: true, submitText: '保存配置',
      fields: [
        combo('car_model', '车种', masterValues('CAR_MODEL'), { required: true, placeholder: '选择或输入车种' }),
        combo('holder_no', 'HOLDER NO', masterValues('HOLDER_NO'), { required: true, placeholder: '选择或输入 HOLDER NO' }),
        { key: 'remark', label: '备注', full: true },
      ],
      extraHtml,
      onMount: root => {
        const box = $('#cfg-lines', root);
        $('#cfg-add-pin', root).addEventListener('click', () => box.insertAdjacentHTML('beforeend', configLineHtml()));
        box.addEventListener('click', e => {
          const btn = e.target.closest('[data-cfg-del]');
          if (!btn) return;
          if ($$('[data-cfg-line]', box).length <= 1) return toast('至少保留一个 PIN NO', 'error');
          btn.closest('[data-cfg-line]').remove();
        });
      },
      collect: root => ({ items: $$('[data-cfg-line]', root).map(line => ({
        pin_no: $('[data-cfg-key="pin_no"]', line).value,
        quantity: Number($('[data-cfg-key="quantity"]', line).value),
      })) }),
      validate: data => {
        if (!data.items.length) return '请至少添加一个 PIN NO';
        const seen = new Set();
        for (const it of data.items) {
          if (!it.pin_no) return '每行的 PIN NO 必填（型号需先在基础数据管理中建档）';
          if (!(Number(it.quantity) > 0)) return '每行的使用数量必须大于 0';
          if (seen.has(it.pin_no)) return `PIN NO ${it.pin_no} 重复，请合并数量`;
          seen.add(it.pin_no);
        }
        return '';
      },
      onSubmit: data => api('/api/configs/batch', { method: 'POST', body: data }),
    });
  }

  function openConfigImport() {
    openForm({
      title: 'Excel 批量导入针配置', submitText: '开始导入',
      fields: [
        { key: 'file', label: '导入文件', type: 'file', required: true, full: true,
          accept: '.xlsx,.xlsm,.csv' },
        { key: 'sheet', label: '工作表名（可选）', placeholder: '留空自动识别第一个有数据的 Sheet' },
        { key: 'mode', label: '重复组合处理', type: 'select', value: 'upsert', options: [
          { value: 'upsert', label: '覆盖数量（默认）' }, { value: 'skip', label: '跳过已存在组合' }] },
      ],
      extraHtml: `<p class="hint">列顺序：车种 / HOLDER NO / PIN NO / 使用数量 / 备注；表头自动识别，无表头按固定列序读取。
        PIN NO 需先在「基础数据管理」建档；新车种或 HOLDER NO 会登记为待核实，到「主数据维护」确认后进入候选。</p>`,
      onSubmit: async data => {
        const fd = new FormData();
        fd.append('file', data.file);
        if (data.sheet) fd.append('sheet', data.sheet);
        fd.append('mode', data.mode);
        state.lastConfigImport = await upload('/api/configs/import', fd, '配置导入');
      },
    });
  }

  async function viewConfigs(el) {
    const f = state.filters.configs || { car_model: '', holder_no: '', keyword: '' };
    const [d, opts] = await Promise.all([
      api('/api/configs?' + qs({ ...f, page: state.page, size: state.size })),
      api('/api/configs/options'),
    ]);
    const st = d.stats || {};
    const imp = state.lastConfigImport;
    const impHtml = imp ? `<div class="card"><div class="card-head"><h3>最近一次批量导入</h3>
        <span class="spacer"></span><button class="btn btn-sm" id="cfg-imp-clear">清除结果</button></div>
      <p class="hint">文件 ${esc(imp.file)} · 工作表 ${esc(imp.sheet)} · ${imp.has_header ? '表头行 ' + imp.header_row : '无表头（固定列序）'} · 操作人 ${esc(imp.operator || '')}</p>
      <p class="hint">共 ${imp.total} 行：新增 ${imp.created} / 覆盖 ${imp.updated} / 跳过 ${imp.skipped} / 失败 ${imp.failed}</p>
      ${(imp.errors || []).length ? `<p class="hint">失败行：${imp.errors.map(e => `第${e.row}行 ${esc(e.pin_no || '')} ${esc(e.error)}`).join('；')}</p>` : ''}
      ${(imp.pending_values || []).length ? `<p class="hint">新值待核实：${imp.pending_values.map(v => esc(v.value)).join('、')}（请到主数据维护确认）</p>` : ''}
      </div>` : '';
    const opt = (vals, cur, all) => `<option value="">${all}</option>` +
      (vals || []).map(v => `<option value="${esc(v)}" ${cur === v ? 'selected' : ''}>${esc(v)}</option>`).join('');
    el.innerHTML = `
      <div class="grid grid-3" style="margin-bottom:16px">
        <div class="kpi"><div class="label">已登记组合（车种 / HOLDER NO）</div>
          <div class="value">${st.groups || 0}<span class="unit">组</span></div></div>
        <div class="kpi"><div class="label">涉及 PIN 型号</div>
          <div class="value">${st.pins || 0}<span class="unit">种</span></div></div>
        <div class="kpi"><div class="label">配置总用量</div>
          <div class="value">${st.total_qty || 0}<span class="unit">支</span></div></div>
      </div>
      <div class="card"><div class="card-head"><h2>针配置清单</h2><span class="spacer"></span>
        <button class="btn btn-sm" id="cfg-template">下载模板</button>
        <button class="btn btn-sm" id="cfg-import" data-write>Excel 批量导入</button>
        <button class="btn btn-sm" id="cfg-export">导出清单</button>
        <button class="btn btn-primary btn-sm" id="cfg-add" data-write>新增登记</button></div>
        <p class="hint">按「车种 → HOLDER NO」登记每个 HOLDER 下分别使用什么 PIN 型号、各用多少。
          同一组合重复登记会覆盖数量，不产生重复行；此清单只描述标准用量，不扣库存、不生成工单。</p>
        <div class="toolbar">
          <div class="field"><span>车种</span><select id="cfg-car">${opt(opts.car_models, f.car_model, '全部车种')}</select></div>
          <div class="field"><span>HOLDER NO</span><select id="cfg-holder">${opt(opts.holders, f.holder_no, '全部 HOLDER')}</select></div>
          <div class="field grow"><span>关键字</span><input id="cfg-key" value="${esc(f.keyword || '')}" placeholder="车种 / HOLDER / PIN NO / 备注"></div>
          <button class="btn btn-primary" id="cfg-search">查询</button>
          <button class="btn" id="cfg-reset">重置</button></div>
        <div id="cfg-table"></div><div id="cfg-pager"></div></div>
      <div class="card"><div class="card-head"><h3>已登记组合</h3></div>
        <div id="cfg-groups"></div></div>
      ${impHtml}`;

    mountTable($('#cfg-table', el), [
      { key: 'car_model', label: '车种' }, { key: 'holder_no', label: 'HOLDER NO' },
      { key: 'pin_no', label: 'PIN NO' }, { key: 'spec', label: '规格描述' },
      { key: 'quantity', label: '使用数量', num: true },
      { key: 'current_qty', label: '现在库', num: true },
      { key: 'remark', label: '备注' },
      { key: 'created_by', label: '录入人' }, { key: 'updated_at', label: '更新时间' },
    ], d.items, { actions: [
      { label: '编辑', onClick: r => openForm({ title: `编辑配置 · ${r.car_model} / ${r.holder_no}`, fields: [
        { key: '_group', label: '组合', type: 'static', value: `${r.car_model} / ${r.holder_no}` },
        { key: 'pin_no', label: 'PIN NO', type: 'select', options: pinOptions(), value: r.pin_no, required: true },
        { key: 'quantity', label: '使用数量', type: 'number', value: r.quantity, required: true },
        { key: 'remark', label: '备注', full: true, value: r.remark },
      ], onSubmit: data => api(`/api/configs/${r.config_id}`, { method: 'PUT', body: data }) }) },
      { label: '删除', cls: 'btn-danger', onClick: r => openConfirm('删除配置',
        `确认删除 ${r.car_model} / ${r.holder_no} 下 ${r.pin_no} 的配置？`,
        () => api(`/api/configs/${r.config_id}`, { method: 'DELETE' })) },
    ] });
    mountPager($('#cfg-pager', el), d.total, d.page, d.size, p => { state.page = p; render(); });
    mountTable($('#cfg-groups', el), [
      { key: 'car_model', label: '车种' }, { key: 'holder_no', label: 'HOLDER NO' },
      { key: 'pin_count', label: 'PIN 型号数', num: true }, { key: 'qty_sum', label: '配置总用量', num: true },
    ], opts.groups, { actions: [
      { label: '删除整组', cls: 'btn-danger', onClick: r => openConfirm('删除整组配置',
        `确认删除 ${r.car_model} / ${r.holder_no} 下全部 ${r.pin_count} 条配置？`,
        () => api('/api/configs/group?' + qs({ car_model: r.car_model, holder_no: r.holder_no }),
          { method: 'DELETE' })) },
    ] });

    $('#cfg-add', el).addEventListener('click', openConfigForm);
    $('#cfg-import', el).addEventListener('click', openConfigImport);
    $('#cfg-template', el).addEventListener('click', () =>
      download('/api/configs/template', '针配置清单导入模板.xlsx').catch(e => toast(e.message, 'error')));
    const clearImp = $('#cfg-imp-clear', el);
    if (clearImp) clearImp.addEventListener('click', () => { state.lastConfigImport = null; render(); });
    $('#cfg-export', el).addEventListener('click', () =>
      download('/api/export/query', '针配置清单.xlsx',
        { method: 'POST', body: { entity: 'configs', format: 'xlsx' } }).catch(e => toast(e.message, 'error')));
    $('#cfg-search', el).addEventListener('click', () => {
      state.filters.configs = { car_model: $('#cfg-car', el).value, holder_no: $('#cfg-holder', el).value,
        keyword: $('#cfg-key', el).value.trim() };
      state.page = 1; render();
    });
    $('#cfg-reset', el).addEventListener('click', () => {
      state.filters.configs = {}; state.page = 1; render();
    });
  }

  /* ---------------- 视图：关于与更新 ---------------- */
  async function viewAbout(el) {
    const [info, cfg] = await Promise.all([
      api('/api/about'),
      isAdmin() ? api('/api/update/settings') : Promise.resolve({ settings: null }),
    ]);
    const i = info.info;
    const s = cfg.settings;
    const val = (v) => esc(v === null || v === undefined ? '' : v);
    const yn = (on) => `<option value="0" ${on === '1' ? '' : 'selected'}>否</option>
      <option value="1" ${on === '1' ? 'selected' : ''}>是</option>`;
    // 运行模式自检：一眼看出当前是生产还是开发、启动方式与环境变量有没有配错
    const envHtml = (e) => e ? `<div class="env-box ${e.mode}">
        <div class="env-line"><b>${val(e.label)}</b> · ${val(e.wsgi)} · ${val(e.listen)}
          <span class="env-state ${e.ok ? 'ok' : 'bad'}">${e.ok ? '启动方式正确' : '启动方式待核对'}</span></div>
        <p class="hint">${val(e.hint)}</p>
        <ul class="env-checks">${(e.checks || []).map(c =>
          `<li class="${c.ok ? 'ok' : 'bad'}"><span>${c.ok ? '✓' : '✗'}</span>${val(c.label)}：${val(c.detail)}</li>`).join('')}</ul>
      </div>` : '';
    const settingHtml = s ? `
      <div class="card"><div class="card-head"><h3>仓库 / 代理 IP / 加速设置</h3><span class="spacer"></span>
        <button class="btn btn-primary btn-sm" id="ab-save" data-write>保存设置</button></div>
        <div class="form-grid">
          <div class="field full"><span>GitHub 仓库地址 <em class="req">*</em></span>
            <input id="ab-repo" value="${val(s.repo_url)}" placeholder="https://github.com/owner/repo"></div>
          <div class="field"><span>分支</span><input id="ab-branch" value="${val(s.repo_branch)}" placeholder="main"></div>
          <div class="field"><span>启用代理</span><select id="ab-proxy-on">${yn(s.proxy_enabled)}</select></div>
          <div class="field"><span>代理 IP</span><input id="ab-proxy-ip" value="${val(s.proxy_ip)}" placeholder="127.0.0.1 或 http://10.0.0.1:7890"></div>
          <div class="field"><span>代理端口</span><input type="number" id="ab-proxy-port" value="${val(s.proxy_port)}" min="1" max="65535" placeholder="7890"></div>
          <div class="field"><span>代理账号（可选）</span><input id="ab-proxy-user" value="${val(s.proxy_user)}"></div>
          <div class="field"><span>代理密码（可选）</span><input type="password" id="ab-proxy-pass" value="${val(s.proxy_password)}"></div>
          <div class="field"><span>启用镜像加速</span><select id="ab-mirror-on">${yn(s.mirror_enabled)}</select></div>
          <div class="field full"><span>加速地址前缀</span><input id="ab-mirror-prefix" value="${val(s.mirror_prefix)}" placeholder="https://ghfast.top/"></div>
          <div class="field"><span>网络超时（秒）</span><input type="number" id="ab-timeout" value="${val(s.timeout)}" min="1" max="120"></div>
          <div class="field"><span>并发分片数（下载加速）</span><input type="number" id="ab-concurrent" value="${val(s.concurrent)}" min="1" max="8"></div>
        </div>
        <p class="hint">代理对检查更新、git pull 与更新包下载同时生效；镜像加速把 codeload 地址前置为加速站，服务端支持 Range 时按分片数并发下载。</p></div>` : '';
    el.innerHTML = `
      <div class="grid grid-2">
        <div class="card"><div class="card-head"><h3>系统信息</h3><span class="spacer"></span>
          <span class="env-badge ${i.environment && i.environment.mode === 'production' ? 'prod' : 'dev'}">
            ${val(i.environment ? i.environment.label : '开发环境')}</span></div>
          ${envHtml(i.environment)}
          <ul class="list-plain">
            <li>名称 / 版本：${val(i.app_name)} · v${val(i.version)}</li>
            <li>运行环境：Python ${val(i.python)} · Flask ${val(i.flask)} · SQLite ${val(i.sqlite)}</li>
            <li>服务地址：${val(i.host)}:${val(i.port)}</li>
            <li>项目目录：${val(i.root)}</li>
            <li>数据库：${val(i.db_path)}（${Math.round((i.db_size || 0) / 1024)} KB）</li>
            <li>数据表 ${val(i.tables)} 张 / 记录 ${val(i.records)} 行</li>
            <li>代码工作区：${i.git_workspace ? 'Git 仓库（更新走 git pull）' : '目录部署（更新走 zip 同步）'}</li>
            <li>仓库：<a href="${val(i.repo_url)}" target="_blank" rel="noopener">${val(i.repo_url)}</a> · 分支 ${val(i.branch)}</li>
          </ul></div>
        <div class="card"><div class="card-head"><h3>版本与更新</h3><span class="spacer"></span>
          ${isAdmin() ? `<button class="btn btn-sm" id="ab-check">检查更新</button>
          <button class="btn btn-primary btn-sm" id="ab-pull" data-write>拉取更新</button>` : ''}</div>
          <ul class="list-plain">
            <li>当前版本标识：${val(i.current_commit ? i.current_commit.slice(0, 12) : '未记录')}</li>
            <li>最后检查：${val(i.last_check || '未检查')}</li>
            <li>最后更新：${val(i.last_update || '未更新')}</li>
            <li>代理：${i.proxy_enabled === '1' ? '已启用' : '未启用'} · 加速：${i.mirror_enabled === '1' ? '已启用' : '未启用'}</li>
          </ul>
          <div class="divider"></div>
          <div id="ab-result" class="hint">点击「检查更新」获取远端最新提交（Git 工作区走 git ls-remote，否则走 GitHub API）；「拉取更新」会覆盖代码文件并自动留备份，完成后重启服务生效。</div></div>
      </div>
      ${settingHtml}`;

    const setResult = (html) => { $('#ab-result', el).innerHTML = html; };
    const checkBtn = $('#ab-check', el);
    if (checkBtn) checkBtn.addEventListener('click', async () => {
      progressStart('检查更新…'); progressSet(null, '连接 GitHub API…');
      try {
        const d = await api('/api/update/check');
        progressDone(d.online, d.online ? '检查完成' : '检查失败');
        if (d.online) {
          setResult(`<b>最新版本</b> ${esc((d.latest_sha || '').slice(0, 12))}`
            + (d.latest_date ? ` · ${esc(d.latest_date)}` : '')
            + ` · 来源 ${esc(d.source || '')}<br>`
            + `提交说明：${esc(d.latest_message || '')}<br>`
            + `当前：${esc((d.current_commit || '未记录').slice(0, 12))} · ${d.has_update ? '有新版本可拉取' : '已是最新'}`
            + (d.git_fallback ? `<br><span class="hint">git 数据源不可用已降级：${esc(d.git_fallback)}</span>` : ''));
          toast('检查更新完成', 'ok');
        } else {
          setResult('检查失败：' + esc(d.error || 'GitHub 不可达，可配置代理或镜像加速'));
          toast('检查更新失败', 'error');
        }
      } catch (e) {
        progressDone(false, '检查失败'); setResult('检查失败：' + esc(e.message)); toast(e.message, 'error');
      }
    });
    const pullBtn = $('#ab-pull', el);
    if (pullBtn) pullBtn.addEventListener('click', () => openConfirm('拉取更新',
      '将从 GitHub 拉取代码并覆盖系统代码文件（不动数据库、上传附件与 .workbuddy），更新前自动留代码备份。完成后需重启服务生效，确认继续？',
      async () => {
        progressStart('拉取更新…'); progressSet(null, '下载更新包…');
        try {
          const d = await api('/api/update/pull', { method: 'POST' });
          progressDone(true, '拉取完成');
          setResult(`<b>拉取完成</b>：${d.mode === 'git' ? 'git pull' : 'ZIP 同步'} · ${esc(d.branch)}`
            + `<br>覆盖文件 ${val(d.files || 0)} 个 · 分片 ${val(d.parts || 1)}`
            + (d.backup ? `<br>代码备份：${esc(d.backup)}` : '')
            + (d.output ? `<br>${esc(d.output)}` : '')
            + '<br>请重启服务使新代码生效。');
          toast('更新已拉取，请重启服务', 'ok');
        } catch (e) {
          progressDone(false, '拉取失败');
          setResult('拉取失败：' + esc(e.message));
          throw e;
        }
      }));
    const saveBtn = $('#ab-save', el);
    if (saveBtn) saveBtn.addEventListener('click', async () => {
      const body = {
        repo_url: $('#ab-repo', el).value.trim(), repo_branch: $('#ab-branch', el).value.trim() || 'main',
        proxy_enabled: $('#ab-proxy-on', el).value, proxy_ip: $('#ab-proxy-ip', el).value.trim(),
        proxy_port: $('#ab-proxy-port', el).value, proxy_user: $('#ab-proxy-user', el).value.trim(),
        proxy_password: $('#ab-proxy-pass', el).value,
        mirror_enabled: $('#ab-mirror-on', el).value, mirror_prefix: $('#ab-mirror-prefix', el).value.trim(),
        timeout: $('#ab-timeout', el).value, concurrent: $('#ab-concurrent', el).value,
      };
      if (!body.repo_url) return toast('仓库地址必填', 'error');
      try {
        await api('/api/update/settings', { method: 'PUT', body });
        toast('设置已保存', 'ok');
        await loadOptions();
      } catch (e) {
        setResult('保存失败：' + esc(e.message));
        toast(e.message, 'error');
      }
    });
  }

  /* ---------------- 路由与启动 ---------------- */
  const views = {
    dashboard: viewDashboard, board: viewBoard, pins: viewPins, transactions: viewTransactions,
    orders: viewOrders, history: viewHistory, seals: viewSeals, reports: viewReports,
    exports: viewExports, attachments: viewAttachments, logs: viewLogs, master: viewMaster,
    configs: viewConfigs, permissions: viewPermissions, about: viewAbout,
  };
  const titles = {
    dashboard: '数据驾驶舱', board: '库存看板', pins: '基础数据管理', transactions: '出入库流水',
    orders: '更换工单', history: '历史追溯', seals: '封条管理', reports: '报表中心',
    exports: '导出与备份', attachments: '附件资料', logs: '日志管理', master: '主数据维护',
    configs: '针配置清单', permissions: '权限管理', about: '关于与更新',
  };

  async function render() {
    const el = $('#view');
    // 每次渲染前拉最新候选源（下拉字典/人员/PIN/本账号页签权限），
    // 保证上个页面保存的数据切页后立即可用，不需要手动刷新浏览器
    await loadOptions();
    // 只读角色如果被切到越权页签（例如手工改 URL 状态），退回第一个可见页签
    if (!canOpen(state.tab)) state.tab = allowedTabs()[0];
    $('#page-title').textContent = titles[state.tab] || '';
    $$('#nav .nav-item').forEach(b => b.classList.toggle('active', b.dataset.tab === state.tab));
    el.innerHTML = '<div class="loading">加载中…</div>';
    try {
      await views[state.tab](el);
      // 渲染完再摘掉写操作按钮：视图里有按 id 绑事件，先摘会导致绑定失败
      if (!canWrite()) $$('[data-write]', el).forEach(n => n.remove());
    }
    catch (e) {
      el.innerHTML = `<div class="card"><h3>加载失败</h3><p class="hint">${esc(e.message)}</p>
        <button class="btn" id="retry-btn">重试</button></div>`;
      $('#retry-btn').addEventListener('click', render);
    }
  }

  // 账号决定可见窗口：不在权限表里的页签直接从侧栏移除
  function applyNavPerm() {
    $$('#nav .nav-item').forEach(b => {
      const tab = b.dataset.tab;
      // 管理员永远能看到「权限管理」，即使权限表被误改也不会把自己锁在外面
      const ok = tab === 'permissions' ? isAdmin() : canOpen(tab);
      b.classList.toggle('hidden', !ok);
      if (!ok && tab === state.tab) state.tab = allowedTabs()[0];
    });
  }

  function navigate(tab) {
    if (!views[tab] || !canOpen(tab)) {
      if (tab && !canOpen(tab)) toast('当前账号无权访问该页面', 'error');
      return;
    }
    state.tab = tab; state.page = 1;
    $('#sidebar').classList.remove('open');
    $('#sidebar-mask').classList.remove('open');
    render();
  }

  async function loadOptions() {
    try { state.options = await api('/api/meta/options'); }
    catch (e) { toast(e.message, 'error'); }
    try {
      const p = await api('/api/permissions/me');
      state.roleTabs = p.tabs || null;
    } catch (_e) { state.roleTabs = null; }  // 取不到就用兜底矩阵，不阻断登录
  }

  async function boot() {
    $('#login-view').classList.add('hidden');
    $('#app-shell').classList.remove('hidden');
    $('#user-badge').textContent = `${state.user.name} · ${label(state.user.role)}${state.user.team_group ? ' / ' + state.user.team_group : ''}`;
    $('#login-error').textContent = '';
    await loadOptions();                 // 先拿到本账号页签权限
    state.tab = allowedTabs()[0];        // 每次登录都从该角色能看到的第一页开始
    applyNavPerm();                      // 权限表到位后再刷侧栏，避免用兜底矩阵渲染
    await render();
  }

  $('#login-form').addEventListener('submit', async e => {
    e.preventDefault();
    const btn = $('#login-form button[type=submit]');
    btn.disabled = true; btn.textContent = '登录中…';
    try {
      const d = await api('/api/auth/login', { method: 'POST', body: {
        username: $('#login-username').value.trim(), password: $('#login-password').value } });
      state.user = d.user;
      await boot();
    } catch (err) {
      $('#login-error').textContent = err.message;
    } finally { btn.disabled = false; btn.textContent = '登 录'; }
  });

  $('#logout-btn').addEventListener('click', async () => {
    try { await api('/api/auth/logout', { method: 'POST' }); } catch (_e) { /* 会话已失效时同样回到登录页 */ }
    state.user = null; showLogin();
  });
  $('#nav').addEventListener('click', e => {
    const b = e.target.closest('.nav-item');
    if (b) navigate(b.dataset.tab);
  });
  $('#menu-btn').addEventListener('click', () => {
    $('#sidebar').classList.toggle('open');
    $('#sidebar-mask').classList.toggle('open');
  });
  $('#sidebar-mask').addEventListener('click', () => {
    $('#sidebar').classList.remove('open');
    $('#sidebar-mask').classList.remove('open');
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') $('#modal-root').innerHTML = ''; });

  (async () => {
    try {
      const d = await api('/api/auth/me');
      if (d.user) { state.user = d.user; await boot(); }
      else showLogin();
    } catch (_e) { showLogin(); }
  })();
})();

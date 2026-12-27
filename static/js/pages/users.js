/* 用户与权限：巡检员/复核员/管理员角色、菜单权限与项目/路段/任务数据权限 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  const tbody = document.getElementById('userTableBody');
  let items = [];

  async function load() {
    const res = await API.get('/api/users');
    if (!res) return;
    items = res.items || [];
    tbody.innerHTML = items.map((u) => `
      <tr data-id="${u.id}">
        <td class="mono fw-semibold">${esc(u.username)}</td>
        <td>${esc(u.display_name)}</td>
        <td><span class="status-badge ${u.role === 'admin' ? 'info' : 'neutral'}">${esc(u.role_label)}</span></td>
        <td class="small text-muted-2">${esc(u.menus)}</td>
        <td class="small">${esc(u.data_scope)}</td>
        <td class="small text-muted-2 nowrap">${UI.fmtTime(u.updated_at)}</td>
        <td>${UI.badge(u.enabled ? 'enabled' : 'disabled')}</td>
        <td><div class="table-actions">
          <button class="btn btn-light-border btn-sm" data-act="edit">编辑权限</button>
          <button class="btn btn-danger-soft btn-sm" data-act="delete">删除</button>
        </div></td>
      </tr>`).join('');
  }

  function form(u) {
    const isEdit = !!u;
    UI.openModal({
      title: isEdit ? '编辑用户权限' : '新建用户', icon: 'bi bi-person',
      body: `<form id="userForm"><div class="row">
        <div class="col-md-6 mb-3"><label class="form-label">用户名<span class="req">*</span></label>
          <input class="form-control" name="username" required value="${esc(isEdit ? u.username : '')}" ${isEdit ? 'disabled' : ''}></div>
        <div class="col-md-6 mb-3"><label class="form-label">显示名称<span class="req">*</span></label>
          <input class="form-control" name="display_name" required value="${esc(isEdit ? u.display_name : '')}"></div>
        <div class="col-md-6 mb-3"><label class="form-label">角色</label>
          <select class="form-select" name="role">
            <option value="inspector" ${isEdit && u.role === 'inspector' ? 'selected' : ''}>巡检员</option>
            <option value="reviewer" ${isEdit && u.role === 'reviewer' ? 'selected' : ''}>复核员</option>
            <option value="admin" ${isEdit && u.role === 'admin' ? 'selected' : ''}>管理员</option>
          </select></div>
        <div class="col-md-6 mb-3"><label class="form-label">数据权限（项目 / 路段 / 任务）</label>
          <input class="form-control" name="data_scope" value="${esc(isEdit ? u.data_scope : 'G320 项目')}"></div>
        <div class="col-12 mb-3"><label class="form-label">菜单权限</label>
          <input class="form-control" name="menus" value="${esc(isEdit ? u.menus : '仪表板、检测数据、检测任务、缺陷记录、报告导出、巡检助手')}"></div>
        <div class="col-12">${isEdit ? `<div class="form-check"><input class="form-check-input" type="checkbox" name="enabled" ${u.enabled ? 'checked' : ''}>
          <label class="form-check-label small">启用账号</label></div>` : '<div class="form-text-help">新用户默认启用，密码由认证后端管理。</div>'}</div>
      </div></form>`,
      onSubmit: async (c) => {
        const f = c.querySelector('#userForm');
        if (!f.reportValidity()) return false;
        const fd = new FormData(f);
        const payload = { display_name: fd.get('display_name'), role: fd.get('role'),
          menus: fd.get('menus'), data_scope: fd.get('data_scope') };
        if (isEdit) payload.enabled = fd.get('enabled') === 'on';
        else payload.username = fd.get('username');
        const res = isEdit ? await API.put(`/api/users/${u.id}`, payload) : await API.post('/api/users', payload);
        if (res) { UI.toast('用户与权限已保存'); load(); }
        return !!res;
      },
    });
  }

  tbody.addEventListener('click', async (e) => {
    const btn = e.target.closest('button[data-act]');
    if (!btn) return;
    const u = items.find((x) => x.id === Number(btn.closest('tr').dataset.id));
    if (!u) return;
    if (btn.dataset.act === 'edit') form(u);
    else {
      const ok = await UI.confirm({ title: '删除用户', message: `确定删除「${u.display_name}」吗？`, danger: true, confirmText: '删除' });
      if (!ok) return;
      if (await API.del(`/api/users/${u.id}`)) { UI.toast('用户已删除'); load(); }
    }
  });
  document.getElementById('userCreate').addEventListener('click', () => form(null));
  document.getElementById('userRefresh').addEventListener('click', load);
  load();
})();

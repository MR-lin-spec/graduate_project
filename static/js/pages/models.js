/* 缺陷类别字典、YOLO 模型版本、权重上传、灰度切换与 VLM 提示词 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  const catBody = document.getElementById('categoryTableBody');
  const modelBody = document.getElementById('modelTableBody');
  let categories = [], models = [];
  const st = { page: 1, pageSize: 20, total: 0, filters: () => ({}) };

  function field(label, name, value, opts) {
    const o = Object.assign({ required: false, type: 'text', col: 6, help: '' }, opts || {});
    let ctrl;
    if (o.type === 'textarea') {
      ctrl = `<textarea class="form-control" name="${name}" rows="3" ${o.required ? 'required' : ''}>${esc(value)}</textarea>`;
    } else if (o.type === 'checkbox') {
      ctrl = `<div class="form-check mt-1"><input class="form-check-input" type="checkbox" name="${name}" ${value ? 'checked' : ''}>
        <label class="form-check-label small">${esc(o.checkLabel || '启用')}</label></div>`;
    } else {
      ctrl = `<input class="form-control" type="${o.type}" name="${name}" value="${esc(value)}" ${o.required ? 'required' : ''} ${o.step ? `step="${o.step}"` : ''}>`;
    }
    return `<div class="col-md-${o.col} mb-3"><label class="form-label">${esc(label)}${o.required ? '<span class="req">*</span>' : ''}</label>${ctrl}
      ${o.help ? `<div class="form-text-help">${esc(o.help)}</div>` : ''}</div>`;
  }

  async function loadCategories() {
    const res = await API.get('/api/categories?limit=100');
    if (!res) return;
    categories = res.items || [];
    catBody.innerHTML = categories.length ? categories.map((c) => `
      <tr data-id="${c.id}">
        <td class="fw-semibold"><span class="swatch" style="display:inline-block;width:8px;height:8px;border-radius:2px;background:${esc(c.color)};margin-right:7px"></span>${esc(c.name)}</td>
        <td class="mono small">${esc(c.code)}</td>
        <td class="small text-muted-2">${esc(c.definition)}</td>
        <td class="small">${esc(c.severity_rules)}</td>
        <td>${UI.badge(c.enabled ? 'enabled' : 'disabled')}</td>
        <td><div class="table-actions">
          <button class="btn btn-light-border btn-sm" data-cat-act="edit">编辑</button>
          <button class="btn btn-danger-soft btn-sm" data-cat-act="delete">删除</button>
        </div></td>
      </tr>`).join('') : UI.emptyRow(6, '暂无缺陷类别', '新建类别并配置严重度规则');
  }

  async function loadModels() {
    const params = new URLSearchParams(Object.assign({}, st.filters(), { page: st.page, page_size: st.pageSize }));
    const res = await API.get(`/api/models?${params}`);
    if (!res) return;
    models = res.items || []; st.total = res.total || 0;
    modelBody.innerHTML = models.length ? models.map((m) => `
      <tr data-id="${m.id}">
        <td class="fw-semibold">${esc(m.name)}<div class="small text-muted-2 mono">${esc(m.version)}</div></td>
        <td class="mono small">${esc(m.file)}</td>
        <td class="small tabular">${esc(m.params)}<div class="text-muted-2">${m.size_mb} MB</div></td>
        <td class="small tabular">${Number(m.map50).toFixed(3)}<div class="text-muted-2">VLM 一致率 ${Number(m.vlm_agreement * 100).toFixed(1)}%</div></td>
        <td class="small tabular">${m.latency_ms} ms<div class="text-muted-2">${m.fps} FPS</div></td>
        <td class="small text-muted-2 nowrap">${UI.fmtTime(m.created_at)}</td>
        <td>${UI.badge(m.enabled ? 'enabled' : 'disabled')}${m.is_gray ? UI.badge('waiting', '灰度') : ''}</td>
        <td><div class="table-actions">
          <button class="btn btn-outline-primary btn-sm" data-model-act="upload">上传 / 选择 ONNX</button>
          ${m.enabled ? `<button class="btn btn-light-border btn-sm" data-model-act="deactivate">停用</button>`
            : `<button class="btn btn-light-border btn-sm" data-model-act="activate">灰度切换</button>`}
          <button class="btn btn-danger-soft btn-sm" data-model-act="delete">删除</button>
        </div></td>
      </tr>`).join('') : UI.emptyRow(8, '暂无模型版本', '先登记 ONNX 模型版本（数据库），再上传本地 .onnx 文件到 MinIO');
    UI.pagination({ barId: 'model', page: st.page, pageSize: st.pageSize, total: st.total,
      onChange: (p, ps) => { st.page = p; st.pageSize = ps; loadModels(); } });
  }

  function openCategory(item) {
    const isEdit = !!item;
    UI.openModal({
      title: isEdit ? '编辑缺陷类别' : '新建缺陷类别', icon: 'bi bi-tags',
      body: `<form id="catForm"><div class="row">
        ${field('类别名称', 'name', isEdit ? item.name : '', { required: true })}
        ${field('类别编码', 'code', isEdit ? item.code : '', { required: true, help: '唯一，仅字母/数字/下划线' })}
        <div class="col-12 mb-3">${field('类别定义', 'definition', isEdit ? item.definition : '', { type: 'textarea' })}</div>
        <div class="col-12 mb-3">${field('严重度规则', 'severity_rules', isEdit ? item.severity_rules : '', { type: 'textarea', help: '供 VLM 依据规范判定严重度' })}</div>
        ${field('标签颜色', 'color', isEdit ? item.color : '#2474F5', { type: 'color' })}
        <div class="col-md-6 mb-3">${field('启用类别', 'enabled', isEdit ? item.enabled : true, { type: 'checkbox', checkLabel: '启用后可由任务选择' })}</div>
      </div></form>`,
      onSubmit: async (c) => {
        const f = c.querySelector('#catForm');
        if (!f.reportValidity()) return false;
        const fd = new FormData(f);
        const payload = { name: fd.get('name'), code: fd.get('code'), definition: fd.get('definition'),
          severity_rules: fd.get('severity_rules'), color: fd.get('color'), enabled: fd.get('enabled') === 'on' };
        const res = isEdit ? await API.put(`/api/categories/${item.id}`, payload) : await API.post('/api/categories', payload);
        if (res) { UI.toast('缺陷类别已保存'); loadCategories(); }
        return !!res;
      },
    });
  }

  function openModelForm() {
    UI.openModal({
      title: '登记模型版本（写入 MySQL 元数据）', icon: 'bi bi-box-arrow-in-up',
      body: `<form id="modelForm"><div class="row">
        ${field('模型名称', 'name', 'RoadDefect-YOLO', { required: true })}
        ${field('版本号', 'version', '', { required: true, placeholder: 'v2.5.0' })}
        ${field('ONNX 文件名', 'file', '', { required: true, placeholder: 'road_defect_v250.onnx', help: '须以 .onnx 结尾，与后续上传的文件同名' })}
        ${field('参数量', 'params', '3.01M')}
        ${field('模型大小 (MB)', 'size_mb', '11.8', { type: 'number', step: '0.1' })}
        <div class="col-12 mb-3">${field('备注', 'note', '', { type: 'textarea' })}</div>
        <div class="col-12"><div class="form-text-help">此处仅登记版本信息到数据库，不上传文件。保存后点击「上传 / 选择 ONNX」：可从本地上传，若数据库/MinIO 中已有 .onnx 对象也可直接选择绑定，无需重复上传；最后「灰度切换」启用。</div></div>
      </div></form>`,
      onSubmit: async (c) => {
        const f = c.querySelector('#modelForm');
        if (!f.reportValidity()) return false;
        const fd = new FormData(f);
        const payload = {};
        for (const [k, v] of fd.entries()) payload[k] = v;
        const res = await API.post('/api/models', payload);
        if (res) { UI.toast('模型版本已登记'); loadModels(); }
        return !!res;
      },
    });
  }

  catBody.addEventListener('click', async (e) => {
    const btn = e.target.closest('button[data-cat-act]');
    if (!btn) return;
    const c = categories.find((x) => x.id === Number(btn.closest('tr').dataset.id));
    if (!c) return;
    if (btn.dataset.catAct === 'edit') openCategory(c);
    else {
      const ok = await UI.confirm({ title: '删除缺陷类别', message: `确定删除「${c.name}」吗？`, danger: true, confirmText: '删除' });
      if (!ok) return;
      if (await API.del(`/api/categories/${c.id}`)) { UI.toast('类别已删除'); loadCategories(); }
    }
  });

  modelBody.addEventListener('click', async (e) => {
    const btn = e.target.closest('button[data-model-act]');
    if (!btn) return;
    const m = models.find((x) => x.id === Number(btn.closest('tr').dataset.id));
    if (!m) return;
    const act = btn.dataset.modelAct;
    if (act === 'upload') {
      const resObj = await API.get('/api/models/objects');
      const objects = (resObj && resObj.items) || [];
      const options = objects.length
        ? objects.map((o) => `<option value="${esc(o.object_key)}">${esc(o.object_key)}（${o.size_mb} MB）</option>`).join('')
        : '<option value="">MinIO 中暂无 .onnx 对象</option>';
      UI.openModal({
        title: `上传 / 选择 ONNX · ${m.name} ${m.version}`, icon: 'bi bi-upload', size: 'md', submitText: '确认',
        body: `<form id="weightForm">
          <div class="form-text-help mb-3">如果数据库/MinIO 中已有 .onnx 模型，可直接选择绑定（无需重复上传）；否则从本地磁盘选择文件上传到 MinIO。</div>
          <div class="form-check mb-2">
            <input class="form-check-input" type="radio" name="src" id="srcLocal" value="local" ${objects.length ? '' : 'checked'}>
            <label class="form-check-label" for="srcLocal">从本地上传 .onnx 文件（写入 MinIO models/${m.id}/）</label>
          </div>
          <input class="form-control mb-3" type="file" name="file" accept=".onnx" id="onnxFileInput">
          <div class="form-check mb-2">
            <input class="form-check-input" type="radio" name="src" id="srcMinio" value="minio" ${objects.length ? 'checked' : 'disabled'}>
            <label class="form-check-label" for="srcMinio">从 MinIO 已有对象中选择（${objects.length} 个）</label>
          </div>
          <select class="form-select" name="object_key" id="onnxObjectSelect" ${objects.length ? '' : 'disabled'}>${options}</select>
        </form>`,
        onSubmit: async (c) => {
          const src = c.querySelector('input[name=src]:checked').value;
          if (src === 'minio') {
            const object_key = c.querySelector('#onnxObjectSelect').value;
            if (!object_key) { UI.toast('请选择 MinIO 中的 .onnx 对象', 'warning'); return false; }
            const res = await API.post(`/api/models/${m.id}/bind`, { object_key });
            if (res) { UI.toast(res.message || '已绑定已有 ONNX 对象'); loadModels(); }
            return !!res;
          }
          const file = c.querySelector('#onnxFileInput').files[0];
          if (!file) { UI.toast('请选择 .onnx 文件', 'warning'); return false; }
          const fd = new FormData(); fd.append('file', file);
          const res = await API.request(`/api/models/${m.id}/upload`, { method: 'POST', body: fd });
          if (res) { UI.toast(res.message || 'ONNX 模型已上传至 MinIO'); loadModels(); }
          return !!res;
        },
      });
    } else if (act === 'deactivate') {
      const ok = await UI.confirm({ title: '停用模型版本', message: `停用 ${m.version} 后需重新启用才能执行检测任务，是否继续？`, confirmText: '停用' });
      if (!ok) return;
      const res = await API.post(`/api/models/${m.id}/deactivate`, {});
      if (res) { UI.toast(`${m.version} 已停用`); loadModels(); }
    } else if (act === 'activate') {
      if (m.enabled) { UI.toast('该版本已是当前主版本', 'info'); return; }
      const ok = await UI.confirm({ title: '灰度切换模型版本', message: `将主版本切换为 ${m.version}？操作将记录审计日志。`, confirmText: '切换' });
      if (!ok) return;
      const res = await API.post(`/api/models/${m.id}/activate`, {});
      if (res) { UI.toast(`已切换至 ${m.version}`); loadModels(); }
    } else {
      const ok = await UI.confirm({ title: '删除模型版本', message: `确定删除 ${m.version} 吗？`, danger: true, confirmText: '删除' });
      if (!ok) return;
      const res = await API.del(`/api/models/${m.id}`);
      if (res) { UI.toast('模型版本已删除'); loadModels(); }
    }
  });

  document.getElementById('categoryCreate').addEventListener('click', () => openCategory(null));
  document.getElementById('modelCreate').addEventListener('click', openModelForm);
  document.getElementById('modelsRefresh').addEventListener('click', () => { loadCategories(); loadModels(); });
  st.filters = () => ({});

  API.get('/api/vlm-prompt', { silent: true }).then((res) => {
    if (res) document.getElementById('vlmPromptEditor').value = res.content || '';
  });
  document.getElementById('vlmPromptSave').addEventListener('click', async () => {
    const res = await API.put('/api/vlm-prompt', { content: document.getElementById('vlmPromptEditor').value });
    if (res) UI.toast('VLM 提示词已保存');
  });
  loadCategories(); loadModels();
})();

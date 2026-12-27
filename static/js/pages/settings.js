/* 系统配置：在线编辑、格式校验、保存与热重载历史 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  const editor = document.getElementById('settingsEditor');
  const statusEl = document.getElementById('settingsStatus');
  const reloadBody = document.getElementById('settingsReloadBody');

  async function load() {
    const res = await API.get('/api/settings');
    if (!res) return;
    editor.value = res.content || '';
    statusEl.textContent = '已加载';
    reloadBody.innerHTML = (res.reload_history || []).map((h) => `
      <tr><td class="small text-muted-2 nowrap">${UI.fmtTime(h.time)}</td><td>${esc(h.scope)}</td>
        <td>${UI.badge(h.result === 'success' ? 'success' : 'failed', h.result === 'success' ? '成功' : '失败')}</td>
        <td class="small text-muted-2">${esc(h.detail)}</td></tr>`).join('');
  }

  async function save(reload) {
    const res = await API.put('/api/settings', { content: editor.value });
    if (!res) return;
    if (reload) {
      const r = await API.post('/api/settings/reload', {});
      if (r) UI.toast('配置已保存并触发热重载');
    } else UI.toast('配置已保存并校验通过');
    statusEl.textContent = '已保存 ' + new Date().toTimeString().slice(0, 8);
    load();
  }

  document.getElementById('settingsSave').addEventListener('click', () => save(false));
  document.getElementById('settingsReload').addEventListener('click', async () => {
    const ok = await UI.confirm({ title: '保存并热重载', message: '将校验配置并通知 YOLO Worker、VLM Consumer、Saver 与 Flask 热重载。继续？', confirmText: '执行' });
    if (ok) save(true);
  });
  load();
})();

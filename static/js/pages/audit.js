/* 审计日志：复核、修正、误报回流、导出、删除与灰度切换全量留痕 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  const tbody = document.getElementById('auditTableBody');
  const st = { page: 1, pageSize: 20, total: 0, filters: () => ({}) };

  async function load() {
    const params = new URLSearchParams(Object.assign({}, st.filters(), { page: st.page, page_size: st.pageSize }));
    const res = await API.get(`/api/audit?${params}`);
    if (!res) return;
    st.items = res.items || []; st.total = res.total || 0;
    tbody.innerHTML = st.items.length ? st.items.map((a) => `
      <tr>
        <td class="small text-muted-2 nowrap">${UI.fmtTime(a.time)}</td>
        <td class="fw-semibold">${esc(a.actor)}</td>
        <td><span class="status-badge info">${esc(a.action)}</span></td>
        <td class="small">${esc(a.target)}</td>
        <td class="small text-muted-2">${esc(a.detail)}</td>
        <td>${UI.badge(a.result === 'success' ? 'success' : 'failed', a.result === 'success' ? '成功' : '失败')}</td>
      </tr>`).join('') : UI.emptyRow(6, '暂无审计记录', '执行复核、导出、删除或灰度切换后将自动留痕');
    UI.pagination({ barId: 'audit', page: st.page, pageSize: st.pageSize, total: st.total,
      onChange: (p, ps) => { st.page = p; st.pageSize = ps; load(); } });
  }

  st.filters = UI.filterBar('auditFilter', () => { st.page = 1; load(); }).values;
  document.getElementById('auditRefresh').addEventListener('click', load);
  window.addEventListener('app:refresh', load);
  load();
})();

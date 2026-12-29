/* 应用外壳：时钟、侧栏折叠、全局刷新、全局搜索、告警通知 */
(function () {
  'use strict';

  const esc = (s) => UI.esc(s);

  function tickClock() {
    const now = new Date();
    const p = (n) => String(n).padStart(2, '0');
    const date = `${now.getFullYear()}-${p(now.getMonth() + 1)}-${p(now.getDate())}`;
    const time = `${p(now.getHours())}:${p(now.getMinutes())}:${p(now.getSeconds())}`;
    document.querySelectorAll('[data-clock]').forEach((el) => {
      el.textContent = el.dataset.clock === 'time' ? time : `${date} ${time}`;
    });
    document.querySelectorAll('.video-time').forEach((el) => { el.textContent = time; });
  }

  function initSidebar() {
    const shell = document.getElementById('appShell');
    const btn = document.getElementById('sidebarToggleBtn');
    if (!shell || !btn) return;
    const saved = localStorage.getItem('sidebar_collapsed');
    if (saved === '1') shell.classList.add('sidebar-collapsed');
    btn.addEventListener('click', () => {
      if (window.innerWidth < 992) {
        shell.classList.toggle('sidebar-open');
      } else {
        shell.classList.toggle('sidebar-collapsed');
        localStorage.setItem('sidebar_collapsed', shell.classList.contains('sidebar-collapsed') ? '1' : '0');
      }
    });
  }

  function initRefresh() {
    const btn = document.getElementById('topbarRefreshBtn');
    if (!btn) return;
    btn.addEventListener('click', () => {
      btn.querySelector('i').classList.add('bi-arrow-repeat');
      window.dispatchEvent(new CustomEvent('app:refresh'));
      try { localStorage.setItem('rdi:refresh', String(Date.now())); } catch (_) {}
      setTimeout(() => btn.querySelector('i').classList.remove('bi-arrow-repeat'), 600);
    });
    window.addEventListener('storage', (e) => {
      if (e.key === 'rdi:refresh') window.dispatchEvent(new CustomEvent('app:refresh'));
    });
  }

  function initGlobalSearch() {
    const input = document.getElementById('globalSearch');
    if (!input) return;
    input.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter') return;
      const q = input.value.trim();
      if (!q) return;
      const page = document.body.dataset.page;
      const target = ['data', 'tasks', 'defects'].includes(page) ? page : 'defects';
      window.location.href = `/${target}?q=${encodeURIComponent(q)}`;
    });
  }

  async function loadNotifications() {
    const box = document.getElementById('topbarNotifList');
    if (!box) return;
    try {
      const res = await API.get('/api/defects?limit=5', { silent: true });
      const items = (res && res.items) || [];
      if (!items.length) {
        box.innerHTML = '<div class="text-center text-muted small py-3">暂无缺陷提醒</div>';
        document.getElementById('notifDot')?.remove();
        return;
      }
      box.innerHTML = items.map((d) => `
        <a href="/defects?id=${encodeURIComponent(d.id)}" class="d-block text-decoration-none px-2 py-2 rounded small" style="color:var(--text-primary)">
          <div class="d-flex justify-content-between align-items-center gap-2">
            <span class="fw-semibold text-truncate">${esc(d.category_name)} · ${esc(d.location.stake)}</span>
            ${UI.badge(d.review_status, d.review_status === 'pending' ? '待复核' : '已复核')}
          </div>
          <div class="text-muted-2 mt-1" style="font-size:11px">${esc(d.location.road_name)} · ${UI.relTime(d.created_at)}</div>
        </a>`).join('');
    } catch (_) {
      box.innerHTML = '<div class="text-center text-muted small py-3">提醒加载失败</div>';
    }
  }

  function initSession() {
    API.get('/api/session', { silent: true }).then((res) => {
      if (!res || !res.user) return;
      const name = res.user.display_name || '用户';
      const role = res.user.role_label || '巡检员';
      document.querySelectorAll('#sidebarUserName').forEach((el) => { el.textContent = name; });
      document.querySelectorAll('#sidebarUserRole').forEach((el) => { el.textContent = role; });
      document.querySelectorAll('#sidebarAvatar').forEach((el) => { el.textContent = name.slice(0, 1); });
      document.querySelectorAll('#topbarUserName').forEach((el) => { el.textContent = `${name} · ${role}`; });
      document.querySelectorAll('#topbarUserAvatar').forEach((el) => { el.textContent = name.slice(0, 1); });
      if (res.user.role !== 'admin') {
        document.querySelectorAll('[data-role="admin"]').forEach((el) => {
          el.title = '仅管理员可访问';
          el.style.opacity = '.55';
        });
      }
    }).catch(() => {});
    const doLogout = (e) => {
      e.preventDefault();
      API.post('/api/logout', {}, { silent: true }).catch(() => {}).finally(() => { window.location.href = '/login'; });
    };
    const logout = document.getElementById('sidebarLogoutBtn');
    if (logout) logout.addEventListener('click', doLogout);
    const topLogout = document.getElementById('logoutBtn');
    if (topLogout) topLogout.addEventListener('click', doLogout);
  }

  document.addEventListener('DOMContentLoaded', () => {
    tickClock();
    setInterval(tickClock, 1000);
    initSidebar();
    initRefresh();
    initGlobalSearch();
    initSession();
    loadNotifications();
    window.addEventListener('app:refresh', loadNotifications);
  });
})();

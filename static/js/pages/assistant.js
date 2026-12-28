/* 巡检助手：业务查询、自然语言创建检测任务草稿（可预览确认）、SSE 工具进度 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  let sessions = [], activeSession = null, mode = 'query', generating = false, stream = null;
  const msgBox = document.getElementById('assistantMessages');
  const historyBox = document.getElementById('assistantHistory');
  const input = document.getElementById('assistantInput');
  const sendBtn = document.getElementById('assistantSendBtn');

  function renderSessions() {
    historyBox.innerHTML = sessions.map((s) => `
      <div class="chat-history-item ${s.id === activeSession ? 'active' : ''}" data-id="${esc(s.id)}" title="右键可单选或全选删除">
        <div class="chat-history-title"><i class="bi bi-chat-square-text me-1 text-muted-3"></i>${esc(s.title)}</div>
        <div class="chat-history-time">${UI.relTime(s.updated_at)}</div>
      </div>`).join('');
  }

  function appendMessage(role, content) {
    const el = document.createElement('div');
    el.className = `chat-msg ${role}`;
    el.innerHTML = `<div class="chat-avatar"><i class="bi ${role === 'user' ? 'bi-person-fill' : 'bi-robot'}"></i></div>
      <div style="min-width:0;max-width:82%"><div class="chat-bubble" data-content></div></div>`;
    el.querySelector('[data-content]').textContent = content || '';
    msgBox.appendChild(el);
    msgBox.scrollTop = msgBox.scrollHeight;
    return el;
  }

  async function loadMessages(sessionId) {
    activeSession = sessionId;
    renderSessions();
    const res = await API.get(`/api/chat/sessions/${encodeURIComponent(sessionId)}/messages`, { silent: true });
    msgBox.innerHTML = '';
    if (res && res.items && res.items.length) res.items.forEach((m) => appendMessage(m.role, m.content));
    else appendMessage('assistant', '您好，我是道路巡检助手。可以查询缺陷统计、任务进度与评定规范，或使用「创建任务草稿」通过自然语言生成待确认的检测任务。');
  }

  function setMode(next) {
    mode = next;
    document.querySelectorAll('.chat-tab').forEach((b) => b.classList.toggle('active', b.dataset.mode === mode));
    document.getElementById('assistantModeHint').textContent = mode === 'draft'
      ? '自然语言生成检测任务草稿，创建前保持可预览确认状态'
      : '查询任务、缺陷统计、路段桩号与规范规则';
  }

  function stop() {
    if (stream) { stream.close(); stream = null; }
    generating = false;
    sendBtn.disabled = false;
    sendBtn.innerHTML = '<i class="bi bi-send-fill"></i>';
    sendBtn.title = '发送';
  }

  function send(text) {
    const q = (text || input.value).trim();
    if (!q || generating) return;
    input.value = '';
    appendMessage('user', q);
    generating = true;
    sendBtn.disabled = true;
    sendBtn.innerHTML = '<i class="bi bi-stop-fill"></i>';
    sendBtn.title = '停止生成';
    const assistantEl = appendMessage('assistant', '');
    const bubble = assistantEl.querySelector('[data-content]');
    let toolCard = null, full = '';

    stream = API.sse(`/api/stream/assistant?q=${encodeURIComponent(q)}&mode=${encodeURIComponent(mode)}`, {
      onMessage: (data) => {
        if (data.type === 'thinking') {
          const think = document.createElement('div');
          think.className = 'chat-think mb-2';
          think.textContent = data.text;
          assistantEl.querySelector('div[style]').insertBefore(think, assistantEl.querySelector('.chat-bubble'));
        } else if (data.type === 'step') {
          if (!toolCard) {
            toolCard = document.createElement('div');
            toolCard.className = 'chat-tool-card';
            toolCard.innerHTML = '<div class="fw-semibold mb-1"><i class="bi bi-magic me-1 text-primary"></i>助手执行进度</div><div class="tool-steps"></div>';
            assistantEl.querySelector('div[style]').appendChild(toolCard);
          }
          const steps = toolCard.querySelector('.tool-steps');
          const row = steps.querySelector(`[data-step="${data.index}"]`) || (() => {
            const div = document.createElement('div'); div.dataset.step = data.index; div.className = 'chat-tool-step'; steps.appendChild(div); return div;
          })();
          row.className = `chat-tool-step ${data.status}`;
          row.innerHTML = `<i class="bi ${data.status === 'done' ? 'bi-check-circle-fill' : 'bi-arrow-repeat'}"></i>Step ${data.index}: ${esc(data.text)}`;
        } else if (data.type === 'task_draft') {
          const t = data.draft;
          const card = document.createElement('div');
          card.className = 'chat-tool-card';
          card.innerHTML = `<div class="d-flex justify-content-between align-items-center mb-2">
            <span class="fw-semibold"><i class="bi bi-list-task me-1 text-primary"></i>检测任务草稿（未创建）</span>
            <span class="status-badge warning"><span class="dot"></span>待确认</span></div>
            <div class="small text-muted-2" style="line-height:1.8">
              名称：${esc(t.name)}<br>数据：${esc(t.data_name)}（${esc(t.road_name)}）<br>
              模型：${esc(t.model_version)} · 模式：${esc(t.mode)}<br>阈值：YOLO ${t.yolo_threshold} / VLM ${t.vlm_threshold} · RAG ${t.rag_enabled ? '开启' : '关闭'}
            </div>
            <div class="mt-2"><button class="btn btn-primary btn-sm" data-confirm-draft><i class="bi bi-plus-lg"></i>确认创建任务（默认未启动）</button></div>`;
          card.querySelector('[data-confirm-draft]').addEventListener('click', async (e) => {
            const btn = e.currentTarget;
            await UI.withLoading(btn, async () => {
              const res = await API.post('/api/tasks', {
                name: t.name, data_ids: t.data_ids, model_id: t.model_id, mode: t.mode,
                yolo_threshold: t.yolo_threshold, vlm_threshold: t.vlm_threshold,
                vlm_enabled: true, low_conf_review: true, rag_enabled: t.rag_enabled,
                evidence_video: t.evidence_video,
              });
              if (res) { UI.toast('检测任务草稿已确认创建（未启动）'); btn.disabled = true; btn.textContent = '已创建'; }
            });
          });
          assistantEl.querySelector('div[style]').appendChild(card);
        } else if (data.type === 'delta') {
          full += data.content || '';
          bubble.textContent = full;
          msgBox.scrollTop = msgBox.scrollHeight;
        } else if (data.type === 'done') stop();
      },
      onError: () => {
        if (!full) bubble.textContent = '流式连接中断，请检查后端服务后重试。';
        stop();
      },
    });
  }

  sendBtn.addEventListener('click', () => { if (generating) stop(); else send(); });
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } });
  document.querySelectorAll('.chat-tab').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));
  document.querySelectorAll('.chat-quick-chip').forEach((c) => c.addEventListener('click', () => {
    if (c.dataset.draft) setMode('draft');
    send(c.dataset.prompt);
  }));
  document.getElementById('assistantNewSession').addEventListener('click', async () => {
    const res = await API.post('/api/chat/sessions', { title: '新的巡检咨询', mode });
    if (res) { sessions.unshift(res.item); await loadMessages(res.item.id); input.focus(); }
  });
  document.getElementById('assistantClear').addEventListener('click', async () => {
    const ok = await UI.confirm({ title: '清空对话', message: '清空当前会话记录？', danger: true, confirmText: '清空' });
    if (!ok || !activeSession) return;
    await API.del(`/api/chat/sessions/${encodeURIComponent(activeSession)}/messages`).catch(() => null);
    msgBox.innerHTML = '';
    appendMessage('assistant', '对话已清空，请问需要查询什么巡检信息？');
  });
  historyBox.addEventListener('click', (e) => {
    const item = e.target.closest('[data-id]');
    if (item) loadMessages(item.dataset.id);
  });
  historyBox.addEventListener('contextmenu', (e) => {
    UI.deleteContextMenu(e, {
      entity: '会话记录', rows: sessions,
      getId: (el) => el.dataset.id,
      getLabel: (el) => (sessions.find((s) => s.id === el.dataset.id) || {}).title || el.dataset.id,
      deleteIds: async (ids) => {
        const res = await API.request('/api/chat/sessions', { method: 'DELETE', body: { ids } });
        if (!res) return false;
        sessions = sessions.filter((s) => !ids.includes(s.id));
        if (ids.includes(activeSession)) {
          activeSession = null;
          if (sessions.length) await loadMessages(sessions[0].id);
          else { msgBox.innerHTML = ''; appendMessage('assistant', '暂无会话，点击「新的巡检咨询」开始对话。'); }
        } else renderSessions();
        return true;
      },
    });
  });

  API.get('/api/chat/sessions', { silent: true }).then((res) => {
    sessions = (res && res.items) || [];
    if (sessions.length) loadMessages(sessions[0].id);
    else document.getElementById('assistantNewSession').click();
  });
})();

/* 统一 API 请求层：超时、错误归一化、失败保留旧数据、SSE 自动重连 */
(function (global) {
  'use strict';

  const config = Object.assign({ apiTimeout: 5000, demoMode: true }, global.APP_CONFIG || {});

  function normalizeError(err, path) {
    if (err && err.name === 'AbortError') {
      return new Error(`请求超时（>${config.apiTimeout / 1000}s）：${path}`);
    }
    if (err && err.message) return err;
    return new Error(`网络不可用：${path}`);
  }

  async function request(path, options) {
    const opts = Object.assign({ method: 'GET', timeout: config.apiTimeout, silent: false }, options || {});
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), opts.timeout);
    const headers = Object.assign({ Accept: 'application/json' }, opts.headers || {});
    let body = opts.body;
    if (body && typeof body === 'object' && !(body instanceof FormData)) {
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(body);
    }
    try {
      const resp = await fetch(path, {
        method: opts.method,
        headers,
        body,
        signal: controller.signal,
        credentials: 'same-origin',
      });
      const text = await resp.text();
      let data = null;
      try { data = text ? JSON.parse(text) : null; } catch (_) { data = { raw: text }; }
      if (!resp.ok) {
        const msg = (data && (data.message || data.error)) || `HTTP ${resp.status}`;
        throw new Error(msg);
      }
      return data;
    } catch (err) {
      const normalized = normalizeError(err, path);
      if (!opts.silent && global.UI && global.UI.toast) {
        global.UI.toast(normalized.message, 'danger');
      }
      throw normalized;
    } finally {
      clearTimeout(timer);
    }
  }

  const API = {
    config,
    request,
    get: (path, opts) => request(path, Object.assign({ method: 'GET' }, opts)),
    post: (path, body, opts) => request(path, Object.assign({ method: 'POST', body }, opts)),
    put: (path, body, opts) => request(path, Object.assign({ method: 'PUT', body }, opts)),
    del: (path, opts) => request(path, Object.assign({ method: 'DELETE' }, opts)),
    /** SSE 订阅，返回 { close() }；错误时通知调用方并支持外部重试 */
    sse(path, handlers) {
      const h = handlers || {};
      let es;
      let closed = false;
      let retryTimer = null;
      function connect() {
        if (closed) return;
        es = new EventSource(path);
        es.onopen = () => { if (h.onOpen) h.onOpen(); };
        es.onerror = () => {
          if (closed) return;
          if (h.onError) h.onError();
          es.close();
          retryTimer = setTimeout(connect, 3000);
        };
        es.onmessage = (evt) => {
          try {
            const data = JSON.parse(evt.data);
            if (h.onMessage) h.onMessage(data, evt);
          } catch (_) {
            if (h.onMessage) h.onMessage({ raw: evt.data }, evt);
          }
        };
        if (h.events) {
          h.events.forEach((name) => {
            es.addEventListener(name, (evt) => {
              try { if (h.onEvent) h.onEvent(name, JSON.parse(evt.data)); }
              catch (_) { /* ignore malformed event */ }
            });
          });
        }
      }
      connect();
      return {
        close() {
          closed = true;
          if (retryTimer) clearTimeout(retryTimer);
          if (es) es.close();
        },
      };
    },
  };

  global.API = API;
})(window);

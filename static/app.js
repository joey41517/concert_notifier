/**
 * Concert Notifier — global JS
 */

// Convert all [data-utc] elements to browser local time
function convertUtcTimestamps() {
  document.querySelectorAll('[data-utc]').forEach(el => {
    const s = el.dataset.utc;
    if (!s) return;
    // SQLite datetime('now') → "2026-02-25 16:19:24" (UTC, no Z suffix)
    const d = new Date(s.trim().replace(' ', 'T') + 'Z');
    if (!isNaN(d.getTime())) {
      el.textContent = d.toLocaleString(undefined, {
        year: 'numeric', month: '2-digit', day: '2-digit',
        hour: '2-digit', minute: '2-digit', second: '2-digit',
        hour12: false,
      });
    }
  });
}
document.addEventListener('DOMContentLoaded', convertUtcTimestamps);

async function runNow(siteId = null) {
  const btn = document.getElementById('runNowBtn');
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>執行中...';
  }

  // Show toast if present
  const toastEl = document.getElementById('runToast');
  let toast = null;
  if (toastEl) {
    toast = new bootstrap.Toast(toastEl, {autohide: false});
    toast.show();
  }

  try {
    const body = siteId ? {site_id: siteId} : {};
    const resp = await fetch('/api/run-now', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body),
    });
    const data = await resp.json();

    if (resp.status === 409) {
      updateToast('⚠️ 已在執行中，請稍候', toast);
    } else {
      updateToast('✅ 爬蟲已啟動，完成後請刷新頁面', toast);
      // Poll for completion
      pollRunStatus(toast, btn);
      return;
    }
  } catch (e) {
    updateToast('❌ 執行失敗：' + e, toast);
  }

  resetBtn(btn);
}

function updateToast(msg, toast) {
  const body = document.getElementById('runToastBody');
  if (body) body.textContent = msg;
}

async function pollRunStatus(toast, btn) {
  let tries = 0;
  const interval = setInterval(async () => {
    tries++;
    try {
      const resp = await fetch('/api/run-status');
      const data = await resp.json();
      if (!data.running) {
        clearInterval(interval);
        const result = data.last_result;
        if (result) {
          const summary = result.map(r =>
            `${r.site_id}: 找到${r.events_found} / 新增${r.events_new} / Calendar${r.events_calendar}`
          ).join('\n');
          updateToast('✅ 完成！\n' + summary, toast);
        } else {
          updateToast('✅ 完成', toast);
        }
        resetBtn(btn);
        setTimeout(() => { if (toast) toast.hide(); }, 5000);
      }
    } catch (e) {
      clearInterval(interval);
      resetBtn(btn);
    }
    if (tries > 120) {  // 10 min timeout
      clearInterval(interval);
      resetBtn(btn);
    }
  }, 5000);
}

async function refreshArtists(btn) {
  if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner-border spinner-border-sm"></span>'; }
  try {
    const resp = await fetch('/api/refresh-artists', {method: 'POST'});
    const data = await resp.json();
    if (data.status === 'ok') {
      alert(`已更新！共 ${data.count} 位藝人`);
      location.reload();
    } else {
      alert('失敗：' + (data.error || JSON.stringify(data)));
    }
  } catch(e) {
    alert('請求失敗：' + e);
  } finally {
    if (btn) { btn.disabled = false; btn.innerHTML = '<i class="bi bi-arrow-clockwise"></i>'; }
  }
}

function resetBtn(btn) {
  if (btn) {
    btn.disabled = false;
    btn.innerHTML = '<i class="bi bi-play-fill me-1"></i>Run Now';
  }
}

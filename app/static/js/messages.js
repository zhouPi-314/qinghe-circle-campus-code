(() => {
  const root = document.querySelector("[data-message-thread]");
  if (!root) return;

  const pollUrl = root.dataset.pollUrl;
  const readUrl = root.dataset.readUrl;
  const csrfToken = root.dataset.csrfToken;
  let lastId = Number(root.dataset.lastId || "0");

  const markRead = async (throughId) => {
    if (!throughId) return;
    const body = new FormData();
    body.set("csrf_token", csrfToken);
    body.set("through_message_id", String(throughId));
    await fetch(readUrl, {
      method: "POST",
      body,
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    });
  };

  const applyReceipts = (receipts) => {
    for (const [messageId, isRead] of Object.entries(receipts || {})) {
      const bubble = root.querySelector(`[data-message-id="${messageId}"]`);
      const state = bubble?.querySelector(".read-state");
      if (state) state.textContent = isRead ? "已读" : "未读";
    }
  };

  const poll = async () => {
    try {
      const response = await fetch(`${pollUrl}?after_id=${lastId}`, {
        credentials: "same-origin",
        headers: { Accept: "application/json" },
      });
      if (!response.ok) return;
      const payload = await response.json();
      applyReceipts(payload.read_receipts);
      if (payload.messages.length) {
        const newest = payload.messages[payload.messages.length - 1].id;
        lastId = Math.max(lastId, newest);
        await markRead(lastId);
        window.location.reload();
      }
    } catch (_error) {
      // 网络暂不可用时保留当前页面，下个轮询周期自动重试。
    }
  };

  if (lastId) markRead(lastId).catch(() => {});
  window.setInterval(poll, 4000);
})();

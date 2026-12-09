const HOST = "org.icp.native";

function nativeRequest(payload) {
  return new Promise((resolve) => {
    try {
      chrome.runtime.sendNativeMessage(HOST, payload, (response) => {
        if (chrome.runtime.lastError) {
          resolve({ ok: false, error: chrome.runtime.lastError.message });
        } else {
          resolve(response || { ok: false, error: "no response" });
        }
      });
    } catch (e) {
      resolve({ ok: false, error: String(e) });
    }
  });
}

function httpsHostname(rawUrl) {
  try {
    const u = new URL(rawUrl);
    return u.protocol === "https:" ? u.hostname : "";
  } catch (_) {
    return "";
  }
}

function stripPassword(cred) {
  const { password: _omitted, ...meta } = cred;
  return meta;
}

const POPUP_FORWARDED = new Set(["ping", "match", "totp"]);

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || typeof message.cmd !== "string") {
    sendResponse({ ok: false, error: "invalid message" });
    return false;
  }

  // Extension popup (no sender.tab, comes from our own extension origin).
  if (!sender.tab) {
    if (sender.id !== chrome.runtime.id || !POPUP_FORWARDED.has(message.cmd)) {
      sendResponse({ ok: false, error: "unauthorized message" });
      return false;
    }
    nativeRequest(message).then(sendResponse);
    return true;
  }

  // Content script: enforce top-level HTTPS frame and derive domain from sender.url,
  // never trusting message.domain supplied by the page/content script.
  if (sender.frameId !== 0) {
    sendResponse({ ok: false, error: "subframes not permitted" });
    return false;
  }
  const domain = httpsHostname(sender.url || (sender.tab && sender.tab.url) || "");
  if (!domain) {
    sendResponse({ ok: false, error: "https required" });
    return false;
  }

  if (message.cmd === "match_meta") {
    nativeRequest({ cmd: "match", domain }).then((resp) => {
      if (!resp || !resp.ok) return sendResponse(resp || { ok: false, error: "no response" });
      sendResponse({
        ok: true,
        credentials: (resp.credentials || []).map(stripPassword),
        aliases: resp.aliases || [],
      });
    });
    return true;
  }

  if (message.cmd === "get_credential") {
    nativeRequest({ cmd: "match", domain }).then((resp) => {
      if (!resp || !resp.ok) return sendResponse(resp || { ok: false, error: "no response" });
      const creds = resp.credentials || [];
      const found = creds.find(
        (c) => c.domain === message.credDomain && c.username === message.username
      );
      if (!found) return sendResponse({ ok: false, error: "credential not found" });
      sendResponse({ ok: true, credential: found });
    });
    return true;
  }

  if (message.cmd === "totp") {
    nativeRequest({ cmd: "totp", domain, username: String(message.username || "") }).then(sendResponse);
    return true;
  }

  sendResponse({ ok: false, error: "unknown message" });
  return false;
});

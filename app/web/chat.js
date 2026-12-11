// HCWMA chat page (build step 5; approval prompts and Stop added in step 9).
// The API token is kept in sessionStorage: it is gone when the tab closes and is never
// written to disk by this page. Model replies are shown with textContent, never as HTML.
"use strict";

const TOKEN_KEY = "hcwma-token";
const el = (id) => document.getElementById(id);
const messagesEl = el("messages");
const statusEl = el("status");
const tokenForm = el("token-form");
const tokenInput = el("token-input");
const chatForm = el("chat-form");
const chatInput = el("chat-input");
const sendButton = el("send");
const forgetButton = el("forget");
const stopButton = el("stop");
const approvalsEl = el("approvals");
const voiceRow = el("voice-row");
const talkButton = el("talk");
const voiceLang = el("voice-lang");
const voiceState = el("voice-state");

// Part B: conversations live on the backend (SQLite in the HCWMA data folder). This page only
// remembers which one is open; the server adds the last few stored turns as context.
let currentId = null; // the open conversation's id; null = a new chat that is not saved yet
const sidebarEl = el("sidebar");
const listEl = el("conversations");
const searchEl = el("chat-search");

function getToken() {
  try { return sessionStorage.getItem(TOKEN_KEY) || ""; } catch { return ""; }
}

function setToken(value) {
  try {
    if (value) sessionStorage.setItem(TOKEN_KEY, value);
    else sessionStorage.removeItem(TOKEN_KEY);
  } catch { /* storage blocked: the token then lasts for this page load only */ }
  memoryToken = value;
}

let memoryToken = getToken();

function showLocked(locked) {
  tokenForm.hidden = !locked;
  chatForm.hidden = locked;
  forgetButton.hidden = locked;
  stopButton.hidden = locked;
  sidebarEl.hidden = locked;
  if (!locked) refreshList();
  if (locked) renderApprovals([]);
  (locked ? tokenInput : chatInput).focus();
}

// ---- build step 9: approval prompts and the stop control ----
// A tool call that needs the owner pauses on the backend. This page asks every second
// whether something is waiting and shows it with Approve / Deny. Only these buttons (and
// the token behind them) can answer; nothing typed into the chat can.

function authHeaders() {
  return { "Content-Type": "application/json", "Authorization": "Bearer " + memoryToken };
}

function renderApprovals(pending) {
  const wanted = new Set(pending.map((p) => p.id));
  for (const card of Array.from(approvalsEl.children)) {
    if (!wanted.has(card.dataset.id)) card.remove();
  }
  for (const item of pending) {
    let card = approvalsEl.querySelector('[data-id="' + item.id + '"]');
    if (!card) {
      card = buildApprovalCard(item);
      approvalsEl.appendChild(card);
    }
    card.querySelector(".who").textContent =
      item.agent + " wants to use " + item.tool + " (tier " + item.tier + ") · " +
      "waits " + item.expires_in_s + " s more, then counts as not approved";
  }
  approvalsEl.hidden = pending.length === 0;
}

function buildApprovalCard(item) {
  const card = document.createElement("div");
  card.className = "approval";
  card.dataset.id = item.id;
  card.setAttribute("role", "alertdialog");
  const title = document.createElement("h2");
  // Opening an app (2026-11-21): Allow once / Always allow / Deny. Only these clicks decide.
  title.textContent = item.can_remember ? "HCWMA wants to open an app" : "HCWMA needs your approval";
  const what = document.createElement("p");
  what.className = "what";
  what.textContent = item.summary; // text only, never HTML
  const who = document.createElement("p");
  who.className = "who";
  const row = document.createElement("div");
  row.className = "row";
  const deny = document.createElement("button");
  deny.type = "button";
  deny.className = "quiet";
  deny.textContent = "Deny";
  const approve = document.createElement("button");
  approve.type = "button";
  approve.textContent = item.can_remember ? "Allow once" : "Approve once";
  deny.addEventListener("click", () => decide(item.id, "deny", card));
  approve.addEventListener("click", () => decide(item.id, "approve", card));
  row.append(deny, approve);
  if (item.can_remember) {
    const always = document.createElement("button");
    always.type = "button";
    always.className = "quiet";
    always.textContent = "Always allow";
    always.title = "Open this app without asking from now on (opening only; revoke on the Apps page)";
    always.addEventListener("click", () => decide(item.id, "always", card));
    row.append(always);
  }
  card.append(title, what, who, row);
  return card;
}

async function decide(id, decision, card) {
  for (const button of card.querySelectorAll("button")) button.disabled = true;
  try {
    const response = await fetch("/approvals/" + encodeURIComponent(id), {
      method: "POST", headers: authHeaders(), body: JSON.stringify({ decision }),
    });
    if (!response.ok) addMessage("error", "That request was no longer waiting for an answer.");
  } catch {
    addMessage("error", "Could not reach the backend.");
  }
  pollApprovals();
}

async function pollApprovals() {
  if (!memoryToken) return;
  try {
    const response = await fetch("/approvals", { headers: authHeaders() });
    if (response.ok) renderApprovals((await response.json()).pending);
  } catch { /* the health line already shows when the backend is gone */ }
}

async function stopEverything() {
  stopButton.disabled = true;
  try {
    const response = await fetch("/stop", { method: "POST", headers: authHeaders() });
    if (response.ok) {
      const body = await response.json();
      // A halted request reports "Stopped" itself, in its own reply.
      if (!body.stopped_tasks) addMessage("error", "Nothing was running.");
    } else {
      addMessage("error", "Stop failed (" + response.status + ").");
    }
  } catch {
    addMessage("error", "Could not reach the backend to stop it.");
  } finally {
    stopButton.disabled = false;
    pollApprovals();
  }
}

// Which model answered (2026-11-26): 🖥 local Qwen, ☁ the owner's cloud model.
function modelLabel(models) {
  if (!models || !models.length) return "⚙ no model (answered by code) · ";
  return models.map((m) => (m.where === "cloud" ? "☁ " : "🖥 ") + (m.model || m.provider))
    .join(" + ") + " · ";
}

function addRetry(messageEl, text, voice, files) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "retry";
  button.textContent = "Retry";
  button.addEventListener("click", () => {
    if (sendButton.disabled) return;
    messageEl.remove();
    send(text, voice, true, files);
  });
  messageEl.appendChild(button);
}

function addMessage(kind, text, meta) {
  const div = document.createElement("div");
  div.className = "msg " + kind;
  div.textContent = text;
  if (meta) {
    const small = document.createElement("span");
    small.className = "meta";
    small.textContent = meta;
    div.appendChild(small);
  }
  messagesEl.appendChild(div);
  messagesEl.scrollTop = messagesEl.scrollHeight;
  return div;
}

async function checkHealth() {
  try {
    const response = await fetch("/health");
    if (!response.ok) throw new Error();
    statusEl.textContent = "backend running on this PC";
    statusEl.classList.remove("bad");
  } catch {
    statusEl.textContent = "backend not reachable";
    statusEl.classList.add("bad");
  }
}

// `voice` is set for a push-to-talk request ({language, meta}). The transcript is sent exactly
// like typed text; only the reply is also spoken.
function replyMeta(body) {
  return modelLabel(body.models) +
    (body.agents && body.agents.length ? "router → " + body.agents.join(" → ") : "router") +
    " · " + body.status + (body.stopped_by ? " (stopped: " + body.stopped_by + ")" : "") +
    " · " + body.tool_calls + " tool calls · " + body.total_s + " s";
}

async function ensureConversation() {
  if (currentId) return currentId;
  const response = await fetch("/conversations", { method: "POST", headers: authHeaders() });
  if (!response.ok) throw new Error("could not start a chat");
  currentId = (await response.json()).id;
  return currentId;
}

// ---- Part D: attach files (button, drop, paste) ----
// The bytes are sent to the backend, which keeps its own copy in the workspace and scans it on
// this PC. The page never names a path. The message only carries the ids.
let attached = []; // {id, name, kind, size}
const attachChips = el("attach-chips");
const attachNotice = el("attach-notice");
const attachInput = el("attach-input");

function renderChips() {
  attachChips.replaceChildren();
  attachChips.hidden = attached.length === 0;
  for (const file of attached) {
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.textContent = "📎 " + file.name + " (" + file.kind + ")";
    const x = document.createElement("button");
    x.type = "button";
    x.textContent = "✕";
    x.title = "Remove this file from the message";
    x.setAttribute("aria-label", "Remove " + file.name);
    x.addEventListener("click", () => {
      attached = attached.filter((f) => f.id !== file.id);
      renderChips();
    });
    chip.appendChild(x);
    attachChips.appendChild(chip);
  }
}

async function uploadFiles(files) {
  for (const file of files) {
    if (attached.length >= 5) { addMessage("error", "At most 5 files per message."); break; }
    try {
      const conversationId = await ensureConversation();
      const response = await fetch(
        "/conversations/" + encodeURIComponent(conversationId) + "/uploads?name=" +
          encodeURIComponent(file.name || "pasted-image.png"),
        {
          method: "POST",
          headers: { "Content-Type": "application/octet-stream", "Authorization": "Bearer " + memoryToken },
          body: file,
        });
      if (!response.ok) {
        let detail = "Upload failed (" + response.status + ").";
        try { const b = await response.json(); if (typeof b.detail === "string") detail = b.detail; } catch { /* generic */ }
        addMessage("error", detail);
        continue;
      }
      const body = await response.json();
      attached.push({ id: body.id, name: body.name, kind: body.kind, size: body.size });
      if (body.notice) { attachNotice.textContent = body.notice; attachNotice.hidden = false; }
      renderChips();
    } catch {
      addMessage("error", "Could not upload the file. Is the backend running?");
    }
  }
}

el("attach").addEventListener("click", () => attachInput.click());
attachInput.addEventListener("change", () => {
  uploadFiles(Array.from(attachInput.files));
  attachInput.value = "";
});
chatForm.addEventListener("dragover", (event) => {
  if (event.dataTransfer && Array.from(event.dataTransfer.types).includes("Files")) {
    event.preventDefault();
    chatForm.classList.add("dragging");
  }
});
chatForm.addEventListener("dragleave", () => chatForm.classList.remove("dragging"));
chatForm.addEventListener("drop", (event) => {
  chatForm.classList.remove("dragging");
  if (event.dataTransfer && event.dataTransfer.files.length) {
    event.preventDefault();
    uploadFiles(Array.from(event.dataTransfer.files));
  }
});
chatInput.addEventListener("paste", (event) => {
  const files = Array.from((event.clipboardData && event.clipboardData.files) || []);
  if (files.length) { event.preventDefault(); uploadFiles(files); }
});

// A stored user message carries "[Attached file: name | kind | size | path]" lines: the page
// shows only the names, never the place of the copy.
function splitAttached(text) {
  const names = [];
  const clean = text.replace(/^\[Attached file: ([^|\]\n]+) \|[^\]\n]*\]$/gm, (_m, name) => {
    names.push(name.trim());
    return "";
  }).trim();
  return { clean, names };
}

function addUserMessage(text, kind, meta) {
  const { clean, names } = splitAttached(text);
  const div = addMessage(kind, clean, meta);
  if (names.length) {
    const small = document.createElement("span");
    small.className = "files";
    small.textContent = "📎 " + names.join(", ");
    div.appendChild(small);
  }
  return div;
}

async function send(text, voice, isRetry, files) {
  files = files || [];
  if (!isRetry) {
    const shown = text + (files.length ? "\n" + files.map((f) => "[Attached file: " + f.name + " | " + f.kind + " | | ]").join("\n") : "");
    addUserMessage(shown, voice ? "user voice" : "user", voice ? voice.meta : undefined);
  }
  const pending = addMessage("assistant pending", "HCWMA is working…");
  sendButton.disabled = true;
  // While this request waits, ask whether HCWMA is starting Ollama, and say so.
  const watch = setInterval(async () => {
    try {
      const r = await fetch("/model/state", { headers: authHeaders() });
      if (!r.ok) return;
      const body = await r.json();
      pending.textContent = body.state === "starting"
        ? "Starting the local model… (this can take up to a minute)"
        : (body.activity || "HCWMA is working…"); // e.g. "Opening WhatsApp…" (fixed text)
    } catch { /* the request itself reports a lost backend */ }
  }, 1000);
  try {
    const conversationId = await ensureConversation();
    const response = await fetch("/chat", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({
        messages: [{ role: "user", content: text }],
        conversation_id: conversationId,
        attachments: files.map((f) => f.id),
      }),
    });
    pending.remove();
    if (response.status === 401) {
      setToken("");
      showLocked(true);
      addMessage("error", "The token was not accepted. Paste it again.");
      return;
    }
    if (!response.ok) {
      let detail = "Request failed (" + response.status + ").";
      try {
        const body = await response.json();
        if (typeof body.detail === "string") detail = body.detail;
      } catch { /* keep the generic message */ }
      const failed = addMessage("error", detail);
      // 2026-12-11: a refused request (low RAM, busy, paused, cloud error) is kept: Retry sends
      // the same text again, as if just typed.
      if (response.headers.get("X-HCWMA-Retry")) addRetry(failed, text, voice, files);
      return;
    }
    const body = await response.json();
    addMessage("assistant", body.reply, replyMeta(body));
    refreshList();
    // e.g. "Answered by the local model: the cloud provider's rate limit was reached."
    for (const note of body.notes || []) addMessage("note", note);
    if (voice) speak(body.reply);
  } catch {
    pending.remove();
    addMessage("error", "Could not reach the backend. Is it still running?");
  } finally {
    clearInterval(watch);
    sendButton.disabled = false;
    chatInput.focus();
  }
}

tokenForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const value = tokenInput.value.trim();
  if (!value) return;
  setToken(value);
  tokenInput.value = "";
  showLocked(false);
  initVoice();
  loadRetention();
  checkSetup();
});

chatForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const files = attached;
  const text = chatInput.value.trim() || (files.length ? "Please look at the attached file." : "");
  if (!text || sendButton.disabled) return;
  chatInput.value = "";
  attached = [];
  attachNotice.hidden = true;
  renderChips();
  send(text, undefined, false, files);
});

chatInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    chatForm.requestSubmit();
  }
});

forgetButton.addEventListener("click", () => {
  setToken("");
  showLocked(true);
});

stopButton.addEventListener("click", () => {
  resetTalk("");
  stopEverything();
});

// ---- build step 14: push-to-talk ----
// The backend opens the microphone only while the talk button or F9 is held, keeps the audio
// in memory and returns what it heard. The transcript is shown and sent like typed text, so
// a voice request meets the same approval cards. Saying "yes" approves nothing: only the
// Approve button on a card can.

const LANG_KEY = "hcwma-voice-lang";
let held = false; // the owner is holding the button or F9
let opening = null; // the /voice/start request, while it is in flight
let listening = false; // the backend microphone is open

function resetTalk(state) {
  held = false;
  listening = false;
  talkButton.classList.remove("listening");
  talkButton.textContent = "Hold to talk (F9)";
  voiceState.textContent = state;
}

async function voicePost(path, body) {
  const response = await fetch(path, {
    method: "POST", headers: authHeaders(), body: body ? JSON.stringify(body) : undefined,
  });
  let data = null;
  try { data = await response.json(); } catch { /* empty body */ }
  if (!response.ok) {
    throw new Error(data && typeof data.detail === "string" ? data.detail : "voice request failed");
  }
  return data;
}

async function startTalk() {
  if (held || opening || listening || sendButton.disabled || talkButton.disabled) return;
  held = true;
  // The microphone takes a moment to open: say "speak now" only once it really listens,
  // so the first words are not lost.
  talkButton.textContent = "Opening microphone…";
  voiceState.textContent = "";
  opening = voicePost("/voice/start", { language: voiceLang.value });
  try {
    await opening;
    listening = true;
    talkButton.classList.add("listening");
    talkButton.textContent = "Listening — speak now, release to send";
  } catch (err) {
    resetTalk("");
    addMessage("error", "Voice: " + err.message);
    return;
  } finally {
    opening = null;
  }
  if (!held) finishTalk(); // released while the microphone was opening
}

async function finishTalk() {
  held = false;
  if (opening || !listening) return; // startTalk() calls back once the microphone is open
  listening = false;
  talkButton.classList.remove("listening");
  talkButton.classList.remove("listening");
  talkButton.textContent = "Hold to talk (F9)";
  voiceState.textContent = "Working out what you said…";
  talkButton.disabled = true;
  try {
    const heard = await voicePost("/voice/stop");
    voiceState.textContent = "";
    if (!heard.text) {
      addMessage("error", "I did not catch anything. Hold the button (or F9) while you speak.");
      return;
    }
    const name = voiceLang.options[voiceLang.selectedIndex].text.replace(" (experimental)", "");
    send(heard.text, {
      language: heard.language,
      meta: "heard (" + name + ") · " + heard.audio_seconds + " s recorded · level " +
        Math.round(heard.peak * 100) + "%" + (heard.peak < 0.03 ? " (very quiet)" : "") +
        " · " + heard.transcribe_seconds + " s to transcribe" +
        (heard.qwen_unloaded ? " · model unloaded to make room: +" +
          (heard.qwen_unload_s + heard.qwen_reload_s).toFixed(1) + " s (unload " +
          heard.qwen_unload_s + " s, reload " + heard.qwen_reload_s + " s)" : "") +
        (heard.debug_file ? " · debug copy " + heard.debug_file : ""),
    });
  } catch (err) {
    resetTalk("");
    addMessage("error", "Voice: " + err.message);
  } finally {
    talkButton.disabled = false;
  }
}

async function speak(text) {
  if (!text) return;
  try { await voicePost("/voice/speak", { text }); } catch { /* the reply is on screen */ }
}

async function initVoice() {
  try {
    const response = await fetch("/voice", { headers: authHeaders() });
    if (!response.ok) return; // no voice service: the row stays hidden
    const info = await response.json();
    voiceRow.hidden = false;
    talkButton.disabled = !info.available;
    if (!info.available) voiceState.textContent = info.reason;
  } catch { /* backend not reachable: the health line says so */ }
  try {
    const saved = localStorage.getItem(LANG_KEY);
    if (saved) voiceLang.value = saved;
  } catch { /* storage blocked: English */ }
}

voiceLang.addEventListener("change", () => {
  try { localStorage.setItem(LANG_KEY, voiceLang.value); } catch { /* not remembered */ }
});
talkButton.addEventListener("pointerdown", (event) => {
  event.preventDefault();
  talkButton.setPointerCapture(event.pointerId);
  startTalk();
});
talkButton.addEventListener("pointerup", finishTalk);
talkButton.addEventListener("pointercancel", finishTalk);
document.addEventListener("keydown", (event) => {
  if (event.key === "F9" && !event.repeat && !chatForm.hidden) {
    event.preventDefault();
    startTalk();
  }
});
document.addEventListener("keyup", (event) => {
  if (event.key === "F9") {
    event.preventDefault();
    finishTalk();
  }
});
window.addEventListener("blur", () => { if (held) finishTalk(); });

// ---- Part B: conversation sidebar (history is stored on the backend) ----

function when(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return "";
  const now = new Date();
  return d.toDateString() === now.toDateString()
    ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" });
}

async function refreshList() {
  if (!memoryToken) return;
  try {
    const q = searchEl.value.trim();
    const response = await fetch("/conversations" + (q ? "?q=" + encodeURIComponent(q) : ""),
      { headers: authHeaders() });
    if (!response.ok) return;
    renderList((await response.json()).conversations);
  } catch { /* the health line shows a lost backend */ }
}

function renderList(items) {
  listEl.replaceChildren();
  el("no-chats").hidden = items.length > 0;
  el("no-chats").textContent = searchEl.value.trim() ? "Nothing found." : "No chats yet.";
  for (const item of items) {
    const li = document.createElement("li");
    li.dataset.id = item.id;
    if (item.id === currentId) li.className = "active";
    const title = document.createElement("div");
    title.className = "title";
    const name = document.createElement("b");
    name.textContent = item.title; // text only, never HTML
    const date = document.createElement("small");
    date.textContent = when(item.updated_at);
    title.append(name, date);
    const acts = document.createElement("span");
    acts.className = "acts";
    acts.append(
      actionButton("✎", "Rename", () => startRename(li, item, name)),
      actionButton("⤓", "Export as Markdown", () => exportChat(item)),
      deleteButton(item),
    );
    li.append(title, acts);
    li.addEventListener("click", (event) => {
      if (event.target.closest(".acts") || event.target.closest("input")) return;
      openConversation(item.id);
    });
    listEl.appendChild(li);
  }
}

function actionButton(label, tip, onClick) {
  const b = document.createElement("button");
  b.type = "button";
  b.textContent = label;
  b.title = tip;
  b.setAttribute("aria-label", tip);
  b.addEventListener("click", (event) => { event.stopPropagation(); onClick(b); });
  return b;
}

function deleteButton(item) {
  // Two clicks: the first turns the button into "Delete?", the second deletes (no pop-up).
  let armed = null;
  const b = actionButton("🗑", "Delete this chat", async () => {
    if (!armed) {
      b.textContent = "Delete?";
      b.className = "sure";
      armed = setTimeout(() => { b.textContent = "🗑"; b.className = ""; armed = null; }, 4000);
      return;
    }
    clearTimeout(armed);
    const response = await fetch("/conversations/" + encodeURIComponent(item.id),
      { method: "DELETE", headers: authHeaders() });
    if (!response.ok) { addMessage("error", "Could not delete that chat."); return; }
    if (item.id === currentId) newChat();
    refreshList();
  });
  return b;
}

function startRename(li, item, nameEl) {
  const input = document.createElement("input");
  input.className = "rename";
  input.value = item.title;
  input.maxLength = 200;
  nameEl.replaceWith(input);
  input.focus();
  input.select();
  let done = false;
  const finish = async (save) => {
    if (done) return;
    done = true;
    const title = input.value.trim();
    if (save && title && title !== item.title) {
      await fetch("/conversations/" + encodeURIComponent(item.id) + "/rename", {
        method: "POST", headers: authHeaders(), body: JSON.stringify({ title }),
      });
    }
    refreshList();
  };
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") finish(true);
    if (event.key === "Escape") finish(false);
  });
  input.addEventListener("blur", () => finish(true));
}

async function exportChat(item) {
  const response = await fetch("/conversations/" + encodeURIComponent(item.id) + "/export",
    { headers: authHeaders() });
  if (!response.ok) { addMessage("error", "Could not export that chat."); return; }
  const blob = await response.blob();
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "hcwma-" + item.id.slice(0, 8) + ".md";
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  addMessage("note", "Exported “" + item.title + "” as " + link.download + " (Downloads folder).");
}

function newChat() {
  currentId = null;
  messagesEl.replaceChildren();
  refreshList();
  chatInput.focus();
}

async function openConversation(id) {
  if (sendButton.disabled) return; // a request is running
  const response = await fetch("/conversations/" + encodeURIComponent(id), { headers: authHeaders() });
  if (!response.ok) { addMessage("error", "Could not open that chat."); return; }
  const body = await response.json();
  currentId = id;
  messagesEl.replaceChildren();
  for (const m of body.messages) {
    if (m.role === "user") { addUserMessage(m.content, "user"); continue; }
    const meta = m.meta || {};
    addMessage("assistant", m.content, meta.status ? replyMeta({
      models: meta.models, agents: meta.agents, status: meta.status, stopped_by: meta.stopped_by,
      tool_calls: meta.tool_calls || 0, total_s: meta.total_s || 0,
    }) : undefined);
  }
  refreshList();
  chatInput.focus();
}

async function loadRetention() {
  try {
    const response = await fetch("/history/settings", { headers: authHeaders() });
    if (response.ok) el("retention").value = String((await response.json()).retention_days || "");
  } catch { /* shown on the next load */ }
}

el("new-chat").addEventListener("click", newChat);
let searchTimer = null;
searchEl.addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(refreshList, 250);
});
el("retention").addEventListener("change", async () => {
  const value = el("retention").value;
  const response = await fetch("/history/settings", {
    method: "POST", headers: authHeaders(),
    body: JSON.stringify({ retention_days: value ? Number(value) : null }),
  });
  addMessage("note", response.ok
    ? (value ? "Chats older than " + value + " days will be deleted automatically."
             : "Chats are kept forever.")
    : "Could not change how long chats are kept.");
  refreshList();
});

// ---- 2026-11-21: first-run wizard and adapter offers ----
const offersEl = el("offers");

async function checkSetup() {
  if (!memoryToken) return;
  try {
    const r = await fetch("/setup/state", { headers: authHeaders() });
    if (r.ok && !(await r.json()).done) { window.location.href = "/setup"; return; }
    const apps = await fetch("/apps/state", { headers: authHeaders() });
    if (apps.ok) renderOffers((await apps.json()).offers);
  } catch { /* the health line shows a lost backend */ }
}

function renderOffers(offers) {
  offersEl.replaceChildren();
  for (const offer of offers) {
    const row = document.createElement("div");
    row.className = "row offer";
    const text = document.createElement("span");
    text.textContent = offer.text; // text only, never HTML
    const yes = document.createElement("button");
    yes.type = "button";
    yes.textContent = "Enable";
    const no = document.createElement("button");
    no.type = "button";
    no.className = "quiet";
    no.textContent = "Not now";
    const answer = async (on) => {
      yes.disabled = no.disabled = true;
      await fetch("/adapters/" + encodeURIComponent(offer.adapter), {
        method: "POST", headers: authHeaders(), body: JSON.stringify({ on, source: "offer" }),
      });
      row.remove();
      offersEl.hidden = offersEl.children.length === 0;
    };
    yes.addEventListener("click", () => answer(true));
    no.addEventListener("click", () => answer(false));
    row.append(text, yes, no);
    offersEl.appendChild(row);
  }
  offersEl.hidden = offers.length === 0;
}

showLocked(!memoryToken);
if (memoryToken) { initVoice(); loadRetention(); }
checkHealth();
checkSetup();
setInterval(pollApprovals, 1000);

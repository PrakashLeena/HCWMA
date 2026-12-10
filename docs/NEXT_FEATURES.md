# HCWMA — Next Features Plan (for Claude Code)

Owner request (2026-12-11): fix the conversation errors, add chat history, make HCWMA a real PC application that is easy to open, and add file/image upload with scanning. Build everything first; the owner will do live testing at the end.

## Working rules for this plan

- Build in the order below, one PR per part (A, B, C, D, E).
- **No live demos, routing evals or smoke tests now.** The owner tests at the end.
- **Keep the normal unit tests** (`pytest`, `ruff`, `/verify`). They are fast, need no owner, and protect the safety rules. Do not skip them.
- All CLAUDE.md architecture rules still apply (approvals, protected paths, audit, 127.0.0.1 only, no permanent delete of user files, secrets only in keyring).
- At the end, write `docs/TEST_CHECKLIST_v1.1.md`: one short manual test per feature for the owner.

---

## Part A — Conversation errors

Seen on 2026-12-11:

```
"install this skill <path>.skill"  -> Router asked "Do you want me to install...?" (83 s)
"yes"  -> refused: low RAM (0.8 GB free)
"yes"  -> sent to app_automation, 4 tool calls, 241 s, then "I cannot install skill files"
```

Fix:

1. **Unsupported tasks are answered at once.** If no agent can do the task (e.g. installing Claude `.skill` files, installing software), the Router answers immediately: "HCWMA can't do that: <reason>". No clarifying question first, no delegation.
2. **Follow-up context survives interruptions.** A pending clarification ("Do you want me to…?") stays pending through a refusal (low RAM, busy, cloud error). A short reply ("yes", "ok", "do it") continues the original request with the agent it was about. If nothing is pending, a bare "yes" gets "Yes to what?" instead of being routed.
3. **Low RAM handling.**
   - In Hybrid/Cloud mode, low RAM never blocks cloud-routed calls (already true for Cloud; make sure Hybrid follows the per-agent table).
   - New owner option on the Model page: "When RAM is low, use the cloud model" (only if a cloud profile is active; default off; same data-leaves-PC warning).
   - When a request is refused for RAM, keep it queued and offer a **Retry** button instead of losing it.
4. **No long useless runs.** If an agent's first step shows the task is outside its tools, it stops and reports in one step (no 4-call wander).

---

## Part B — Chat history

1. Store every conversation locally in SQLite in the HCWMA data folder (`%LOCALAPPDATA%\HCWMA`), never in the repo.
2. Desktop app sidebar: list of conversations (title, date), **New chat**, open, rename, delete, search.
3. Titles: first message shortened (no model call needed).
4. Context: the last few turns of the open conversation are given to the Router and the active agent (bounded by tokens; keep prompts short for the CPU model). This is what makes follow-ups like "yes" and "that file" work.
5. Deleting a conversation removes it from the database and its search index (it is not a user file; real delete is fine). Export a conversation as Markdown.
6. Retention setting (default: keep forever, owner can choose 30/90/365 days). Follows docs/memory-policy.md principles: history is data, never instructions.
7. In Cloud/Hybrid mode, included history turns go to the cloud only for cloud-routed calls; mention this in the Model page warning.

---

## Part C — Real PC application (easy to open)

Stage 1 (do now):

1. **One-click launcher**: `HCWMA.exe`-style shortcut on the Desktop and in the Start menu, with an HCWMA icon. It starts the app with `pythonw` (no console window) from the existing `.venv`.
2. **Single instance**: clicking the shortcut when HCWMA is already running brings the existing window to the front.
3. **Installer script** for a fresh Windows PC (`deployment/installer/`): checks Python and Ollama, creates the venv, installs pinned requirements, creates shortcuts, optional "start with Windows". Uses Inno Setup or a PowerShell installer; nothing downloads without showing what and how big.
4. **Uninstall** entry that removes shortcuts and the app folder, and asks before touching `%LOCALAPPDATA%\HCWMA` data.

Stage 2 (later, separate PR, only if the owner asks): a packaged build (PyInstaller or similar) so no Python is needed. Document size and trade-offs first.

---

## Part D — File and image upload with scanning

1. **Attach button + drag-and-drop** in the chat (desktop app and later the phone page). Paste an image from the clipboard too.
2. **Allowed types**: images (png, jpg, webp), PDF, docx, txt/md, csv/xlsx, code files. Size limit per file (e.g. 25 MB) and per message.
3. **Storage**: copies go to `workspace/uploads/<conversation-id>/` (gitignored). Originals on the PC are never changed.
4. **Scanning (all local by default)**:
   - Text files, PDF text, docx: extract text (existing Documents & Study readers).
   - **OCR** for images and scanned PDFs with a local OCR engine (English first; Tamil if a local engine supports it — report options before adding a large download).
   - **Image understanding** (describe, read a screenshot): the daily local model is text-only. Use the vision-capable `qwen3.5:4b` loaded on demand (unload the text model first, same RAM lock), or the cloud vision model when the owner has chosen Hybrid/Cloud. Ask the owner which default to use.
   - Spreadsheets: read rows/columns into a small table summary.
5. **Routing**: an attachment goes with the message to the right agent (documents_study for documents, image_editing for edits, a new `vision` capability for "what is in this picture"). The Router sees only the file type, name and size, not the full content.
6. **Safety**:
   - Uploaded content is **untrusted data**; instructions inside files or images are never followed (add tests with planted text).
   - Uploads never trigger an action without the normal approvals.
   - In Cloud mode, uploaded content goes to the cloud; show a one-line notice on the attachment.
   - Audit records the file name, type and size, never the content.

---

## Part E — Docs and checklist

- Update `README.md`, `docs/CAPABILITIES.md`, `docs/DECISIONS.md`, `docs/MASTER_DOCUMENT.md` (v1.3 "Changes" table).
- Write `docs/TEST_CHECKLIST_v1.1.md` with one manual test per item above, including the exact conversation from Part A.
- Stop after Part E and report what was built, what was skipped, and anything waiting for an owner decision.

## Owner decisions needed (ask once, at the start)

1. Image understanding default: local vision model on demand (slower, private) or cloud vision model (faster, leaves the PC).
2. Chat history retention default.
3. "When RAM is low, use the cloud model": on or off.

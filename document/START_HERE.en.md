# Getting Started

Follow these simple steps to start orchestrating your project.

## Prerequisites (Must Be Installed on Your PC)
AI tools (Antigravity, Claude Code, Codex, etc.) do not bundle Python internally, so both tools below must be installed on your computer:
- **Git**: Verify with `git --version`
- **Python 3.9+**: Verify with `python3 --version` (`python --version` on Windows; check `Add python.exe to PATH` during Windows setup; no extra `pip` packages required)

[한국어 안내](START_HERE.md)

## 1. Put the kit in your project folder and start
Move the kit files into your project folder (or `git clone` inside it):

- **Local AI Agents · IDE · CLI (Recommended — skip manual launcher)**:
  Open the folder in **Antigravity, Claude Code, Codex CLI**, or any local agent with terminal and file tools, and say **"Start orchestration"**. The agent sets up `.ai_orchestrator/`, starts the web dashboard, and begins as **PM**.
- **Manual launcher (for Web Chat PM or terminal launch)**:
  - **macOS**: `zsh ./start.command`
  - **Windows**: Double-click `start.bat`

## 2. Check the Dashboard and PM Chat
Once started, the background bridge and **web dashboard (`http://127.0.0.1:...`)** run automatically. (If you used the manual launcher, paste the single line between `====` into your PM chat.)

## 3. Configure Roles, Order, and Personas in PM Chat
- **Roles, Workflow Order & Personas**: Tell the PM which roles and order you want (e.g., `Planner → Developer → QA`). If you are unsure, ask **"Recommend a workflow order"**. You can also assign custom personas/missions and models per role.
- **Run Tasks**: Describe your goal and acceptance criteria. The PM executes local thread/CLI roles automatically and shows summaries in chat while keeping full timelines on the web dashboard.
- **Web Chat Roles**: Connect [local-access MCP](https://github.com/smong2/mcp-local-access) first. When a web chat role's turn comes, paste the PM's short instruction into the web chat, and type **`작업완료`** (or **`done`**) in the PM chat once finished. (See [Web Chat Guide](WEB_CHAT_GUIDE.en.md))

---

## Reference

- **Inspect or stop background connections**: Run `zsh ./start.command -list` (Windows: `start.bat -list`)
- **Upgrade an existing project**: Re-running the launcher on an existing project prompts to upgrade while preserving roles, personas, and state (previous files are backed up in `.ai_orchestrator/backups/`).
- **Outputs & Logs**:
  - Work & handoff timeline: `docs/handoff.md`
  - Local review log: `.ai_orchestrator/reviews.jsonl`
  - IT role presets & deliverable templates: `.ai_orchestrator/presets/`

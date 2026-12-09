# MCP Orchestration (OC Kit)

An orchestration kit that lets you coordinate multiple roles (Planner, Designer, Architect, Developer, QA, etc.) from a single **PM** chat, while tracking progress live in the **PM chat** and a **local web dashboard**.

- **Supported OS**: macOS · Windows
- **Required Environment** *(must be installed on your computer — not bundled inside AI tools)*:
  - **Git**: Required to clone the repository (verify with `git --version`)
  - **Python 3.9+**: Required to run the orchestrator and web dashboard (verify with `python3 --version` or `python --version` on Windows; check `Add python.exe to PATH` during Windows setup; no extra `pip` packages needed)

[한국어 문서](README.md)

---

## Quick Start (Local AI Agents · IDE · CLI)

Works across **all local AI agent environments** with terminal and file access — including **Antigravity, Claude Code, Codex CLI**, and similar IDE/CLI agents.

### 1. Put the kit in your working folder
```sh
cd /path/to/your/project
git clone https://github.com/smong2/mcp-my-orchestration.git .
```
*(Or copy the downloaded files into your target project folder.)*

### 2. Tell your agent to start (no manual launcher needed)
Open the project folder in your **local AI agent (Antigravity, Claude Code, Codex CLI, etc.)** and type:

> **"Start orchestration"** (or **"오케스트레이션 시작해 줘"**)

The agent automatically initializes the project, starts the web dashboard, and enters the **PM** role. Follow the PM's prompts to choose roles, workflow order, personas, and models.

*(If you prefer starting the launcher manually: run `zsh ./start.command` on macOS or double-click `start.bat` on Windows.)*

---

> **Using Web Chats (ChatGPT Web, Gemini Web, Claude Web, etc.)?**
> Installing **[local-access MCP](https://github.com/smong2/mcp-local-access)** is required so the web chat can read and write local project files.

## Learn More

- [Detailed Usage Guide (Roles, Workflow Order, Personas, Dashboard)](document/START_HERE.en.md)
- [Web Chat Integration & Using a Web Chat as PM](document/WEB_CHAT_GUIDE.en.md)
- [15 IT Role Presets](templates/presets/it_roles.json) · [Standard Deliverable Templates](templates/presets/deliverable_templates.md)

---

Provided by **mong studio**.

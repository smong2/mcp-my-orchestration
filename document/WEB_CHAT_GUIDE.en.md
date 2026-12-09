# Web Chat Guide

To use web chats (ChatGPT Web, Gemini Web, Claude Web, etc.) in orchestration, the web chat must be able to access your local project folder.

[한국어 안내](WEB_CHAT_GUIDE.md)

---

## Using a Web Chat as a Team Member (Role)

1. **Before you start**
   Connect **[local-access MCP](https://github.com/smong2/mcp-local-access)** to your web chat first.
2. **Tell the PM chat**
   When the PM asks for roles, include **`웹 채팅`** (or **`web chat`**) together with the **model name**.
   - Example: *"Use **web chat Gemini** for Developer"*
   - Example: *"Connect **web chat ChatGPT** as Planner"*
3. **Confirm connection**
   Check the PM's reply to verify the role is connected.
4. **During work**
   When that role's turn arrives, copy the short message from the PM and paste it into the web chat. Once the web chat finishes, type **`작업완료`** (or **`done`**) in the PM chat.

---

## Using a Web Chat as PM (Not Recommended · Advanced)

> Using a **local AI agent (Antigravity, Claude Code, Codex CLI, etc.)** as PM is strongly recommended instead.

1. **Before you start**
   Connect **[local-access MCP](https://github.com/smong2/mcp-local-access)** to the web chat you want to use as PM.
2. **Start the local launcher once**
   Run the launcher in your project folder:
   - **macOS**: `zsh ./start.command`
   - **Windows**: Double-click `start.bat`
3. **Paste the PM start line**
   Copy the single line between `====` in the launcher output and paste it into the web chat.
4. **Keep the background running**
   Follow the PM's prompts to configure roles and tasks. *(Do not stop the background connection, or the web PM will not be able to trigger local runs.)*

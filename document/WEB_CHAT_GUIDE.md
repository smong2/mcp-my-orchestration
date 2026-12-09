# 웹 채팅 연동 및 PM으로 사용하는 방법

웹 채팅(ChatGPT 웹, Gemini 웹, Claude 웹 등)을 오케스트레이션에 참여시키려면, 웹 채팅이 내 컴퓨터의 프로젝트 폴더에 접근할 수 있어야 합니다.

## 필수 준비: `local-access` MCP 설치

웹 채팅에서 역할자(개발자, 기획자, QA 등)나 PM을 수행하려면 **로컬 파일 접근 MCP**가 반드시 필요합니다.

- 설치 저장소: **https://github.com/smong2/mcp-local-access**
- 위 MCP를 설치하고, 사용할 **작업 프로젝트 폴더**에 대한 읽기/쓰기 권한을 연결해 주세요.

---

## 웹 채팅을 역할자(팀원)로 쓸 때

1. PM 채팅에서 역할을 정할 때 해당 역할을 **웹 채팅**으로 지정합니다.
2. 차례가 오면 PM이 `.ai_orchestrator/tasks/<역할>.md` 파일에 작업 내용을 저장하고 짧은 지시문을 보여줍니다.
3. 지시문을 웹 채팅에 붙여넣고, 웹 채팅이 작업을 마친 뒤 **`docs/handoff.md`와 `.ai_orchestrator/state.json`에 결과를 남기면** PM 채팅창에 **`작업완료`**라고 입력합니다.

---

## PM을 웹 채팅으로 사용하려면? (비추천 · 고급)

> **권장하지 않습니다.**
> 웹 채팅은 터미널(프로세스) 실행 권한이 없어 백그라운드 대시보드나 Codex CLI를 직접 띄울 수 없습니다. 가능하면 **Antigravity·Codex처럼 로컬 셸이 있는 환경**을 PM으로 사용하는 것을 권장합니다.

그래도 꼭 웹 채팅을 PM으로 사용하고 싶다면 아래 순서를 추가로 진행하세요.

1. **`local-access` MCP 연결**: 웹 채팅에 [mcp-local-access](https://github.com/smong2/mcp-local-access)를 설치해 작업 폴더 읽기/쓰기를 허용합니다.
2. **로컬 백그라운드 1회 실행**: 작업 폴더에서 `zsh ./start.command` (Windows: `start.bat`)를 직접 실행해 로컬 연결(`bridge.py`)과 웹 대시보드를 먼저 켜둡니다. *(창을 닫아도 백그라운드에서 유지됩니다.)*
3. **PM 시작 한 줄 붙여넣기**: 실행기에 나온 `CONDUCTOR_START.md` 한 줄을 웹 채팅에 붙여넣어 PM을 시작합니다.
4. **주의 사항**: 웹 PM이 `.ai_orchestrator/dispatch.json`에 요청을 쓰면 백그라운드 연결이 2초 간격으로 처리해 `dispatch_result.json`에 결과를 남깁니다. 백그라운드 연결이 꺼지면 웹 PM이 실행 요청을 처리할 수 없으므로 `start.command -list` (Windows: `start.bat -list`)로 상태를 확인하세요.

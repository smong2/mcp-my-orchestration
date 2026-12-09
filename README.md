# MCP Orchestration (OC Kit)

AI 채팅창 하나(**PM**)에서 여러 역할을 조합해 작업을 진행하고, 진행 상황을 **PM 채팅창**과 **웹 대시보드**로 확인하는 오케스트레이션 도구입니다. (macOS · Windows 지원, Python 3.9 이상)

---

## 딱 3단계로 시작하기

### 1. 작업할 폴더에 코드 넣기
```sh
cd /원하는/작업/폴더
git clone https://github.com/smong2/mcp-orchestration.git .
```
*(또는 받은 파일들을 작업 폴더에 그대로 옮기세요.)*

### 2. 실행기 켜기
- **macOS**: `zsh ./start.command`
- **Windows**: `start.bat` 더블클릭

실행하면 현재 폴더가 자동 설정되고, **진행 대시보드(`http://127.0.0.1:...`)**와 **PM 시작 한 줄**이 표시됩니다.
*(Antigravity·Codex처럼 터미널 실행이 가능한 AI 채팅에서는 `start.command` 대신 “이 폴더에서 오케스트레이션 시작해 줘”라고 말로 실행해도 됩니다.)*

### 3. PM 채팅창에 한 줄 붙여넣기
1. 작업 폴더에 연결된 AI 채팅창(Antigravity 등)에 화면의 **구분선(`====`) 사이 한 줄**을 붙여넣습니다.
2. 이후 **PM의 안내에 따라** 역할·성격·모델을 고르고 작업을 요청하면 순서대로 진행됩니다.

> **웹 채팅(ChatGPT · Gemini · Claude 웹 등)을 함께 쓰려면?**
> 웹 채팅이 로컬 파일을 읽고 쓸 수 있도록 **[local-access MCP](https://github.com/smong2/mcp-local-access)** 설치가 필수입니다.

---

## 자세히 보기

- [상세 사용 가이드 (역할·성격·대시보드·종료 방법)](document/START_HERE.md)
- [웹 채팅 연동 및 PM으로 사용하는 방법](document/WEB_CHAT_GUIDE.md)
- [IT 직무 15종 샘플](templates/presets/it_roles.json) · [표준 산출물 문서 양식](templates/presets/deliverable_templates.md)

# MCP Orchestration (OC Kit)

AI 채팅창 하나(**PM**)에서 여러 역할을 조합해 작업을 진행하고, 진행 상황을 **PM 채팅창**과 **웹 대시보드**로 확인하는 오케스트레이션 도구입니다.

- **지원 OS**: macOS · Windows
- **필수 실행 조건** *(사용자 PC에 직접 설치 필요 — AI 툴에 내장되어 있지 않음)*:
  - **Git**: 코드 다운로드(`git clone`)에 필요 (`git --version`으로 확인)
  - **Python 3.9 이상**: 오케스트레이션 및 웹 대시보드 실행에 필요 (`python3 --version` 또는 Windows `python --version`으로 확인, Windows 설치 시 `Add python.exe to PATH` 체크 권장, 별도 `pip` 패키지 설치 불필요)

[English Documentation](README.en.md)

---

## 시작하기 (로컬 AI 에이전트 · IDE · CLI 기준)

터미널과 로컬 파일 접근이 가능한 **모든 로컬 AI 에이전트(Antigravity, Claude Code, Codex CLI 등)**에서 동일하게 사용할 수 있습니다.

### 1. 작업할 폴더에 코드 넣기
```sh
cd /원하는/작업/폴더
git clone https://github.com/smong2/mcp-my-orchestration.git .
```
*(또는 받은 파일들을 작업 폴더에 그대로 옮기세요.)*

### 2. 채팅창에 말하기 (실행기 생략 가능)
작업 폴더를 연 **로컬 AI 에이전트(Antigravity · Claude Code · Codex CLI 등)** 채팅창에 아래 한 마디만 입력하세요.

> **“오케스트레이션 시작해 줘”**

AI가 알아서 설정·대시보드 실행까지 마치고 PM 역할을 시작합니다. 이후 PM의 안내에 따라 역할·작업 순서·성격·모델을 고르고 작업을 요청하면 됩니다.

*(실행기를 직접 켜고 싶다면 macOS는 `zsh ./start.command`, Windows는 `start.bat`을 실행하세요.)*

---

> **웹 채팅(ChatGPT · Gemini · Claude 웹 등)을 함께 쓰려면?**
> 웹 채팅이 로컬 파일을 읽고 쓸 수 있도록 **[local-access MCP](https://github.com/smong2/mcp-local-access)** 설치가 필수입니다.

## 자세히 보기

- [상세 사용 가이드 (역할·순서·성격·대시보드·종료 방법)](document/START_HERE.md)
- [웹 채팅 연동 및 PM으로 사용하는 방법](document/WEB_CHAT_GUIDE.md)
- [IT 직무 15종 샘플](templates/presets/it_roles.json) · [표준 산출물 문서 양식](templates/presets/deliverable_templates.md)

---

Provided by **mong studio**.

# MCP Orchestration (OC Kit) 시작 규칙

사용자가 이 폴더에서 **“오케스트레이션 시작해 줘”** 또는 **“Start orchestration”**(유사한 시작 요청 포함)이라고 말하면 아래 순서대로 즉시 실행한다.

1. 현재 프로젝트 루트에 `.ai_orchestrator/config.json`이 없으면 터미널 도구로 아래 명령을 실행해 초기화와 웹 대시보드를 시작한다.
   ```sh
   python3 scripts/init_project.py menu --background --project .
   ```
   이미 `.ai_orchestrator/config.json`이 있다면 `.ai_orchestrator/bridge.json`을 확인해 백그라운드 연결이 꺼져 있을 때만 위 명령을 실행한다.
2. 이어서 `.ai_orchestrator/CONDUCTOR_START.md`를 읽고 즉시 **PM 역할**을 시작한다.
   - 첫 응답에서 **웹 대시보드 URL(`bridge.json`의 `dashboard_url`)**, 현재 상태, 사용 방법을 짧게 알리고 역할·작업 순서·성격·모델 설정을 안내한다.

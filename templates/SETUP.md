# 이 프로젝트 시작하기

프로젝트 폴더는 `{{PROJECT_ROOT}}`입니다.

1. `start.command`에서 폴더를 확인합니다. 작업 디렉토리가 연결된 **PM 채팅창**에서 화면에 표시된 한 줄을 보내 `.ai_orchestrator/CONDUCTOR_START.md`를 읽게 합니다. 로컬 연결과 진행 대시보드가 백그라운드에서 시작됩니다.
2. PM 채팅에서 필요한 역할·모델·임무(성격)를 정하면 PM이 연결을 시도하고 설정을 마칩니다. 이후 작업을 요청하면 PM이 진행 상황을 채팅창과 웹 대시보드에 표시하며 처리합니다.

작업과 인계는 `docs/handoff.md`, 검수는 `.ai_orchestrator/reviews.jsonl`, IT 직무 샘플과 산출물 양식은 `.ai_orchestrator/presets/`를 확인하세요.

도구 폴더에서 `zsh ./start.command -list`를 실행하면 프로젝트별 대시보드 주소와 상세 정보를 보거나 백그라운드 연결을 종료할 수 있습니다.

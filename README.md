# MCP Orchestration (OC Kit)

AI 채팅창 하나(**PM**)만 연결하면 기획자·디자이너·개발자·QA 등 여러 역할을 조합해 작업을 진행하고, 진행 상황을 **PM 채팅창**과 **로컬 웹 대시보드**에서 한눈에 볼 수 있는 오케스트레이션 도구입니다. (macOS · Windows 지원, Python 3.9 이상)

---

## 딱 3단계로 시작하기

### 1단계. 원하는 작업 폴더에 코드 넣기
작업을 진행할 폴더로 이동한 뒤 코드를 받거나, 받은 도구 파일들을 작업할 폴더 안에 그대로 옮깁니다.
```sh
cd /원하는/작업/폴더
git clone https://github.com/smong2/mcp-orchestration.git .
```
*(이미 다른 파일이 있는 폴더에 넣을 때는 `mcp-orchestration`을 다른 곳에 받은 뒤 파일들을 작업 폴더로 옮기거나, 작업 폴더 안에서 `zsh ./mcp-orchestration/start.command`처럼 실행하면 됩니다.)*

### 2단계. 실행기 켜기 (경로 입력 불필요)
작업 폴더 안에서 바로 실행합니다. CLI에서 경로를 묻지 않고 현재 폴더에 자동으로 설치·실행됩니다.
- **macOS**:
  ```sh
  zsh ./start.command
  ```
- **Windows**: `start.bat`을 더블클릭하거나 터미널에서 실행:
  ```bat
  start.bat
  ```

실행하면:
1. 현재 폴더 안에 `.ai_orchestrator/` 설정이 자동으로 준비됩니다.
2. 백그라운드 연결과 **진행 대시보드(`http://127.0.0.1:...`)**가 자동으로 켜집니다.
3. 화면에 **PM 시작 문구 한 줄**이 표시됩니다.

### 3단계. PM 채팅창에 한 줄 붙여넣기
1. 작업 폴더에 접근할 수 있는 AI 채팅창(Antigravity 등)을 하나 엽니다.
2. 2단계 화면의 구분선(`====`) 사이에 나온 한 줄을 그대로 복사해 붙여넣고 실행합니다.
3. 그다음부터는 **PM이 한 단계씩 물어보고 안내해 줍니다**:
   - **역할·성격·모델 설정**: 필요한 역할과 각 역할의 성격/임무, 사용할 모델(또는 웹 채팅 여부)을 알려주면 PM이 연결을 시도하고 설정을 마칩니다.
   - **작업 진행**: 원하는 작업을 요청하면 PM이 순서대로 역할을 실행하고, 핵심 진행 내용은 PM 채팅창에, 상세 기록은 웹 대시보드에 표시합니다.
   - **웹 채팅(MCP) 역할이 있는 경우**: PM이 만들어 준 작업 파일 경로를 웹 채팅에 전달하고, 웹 채팅이 끝나면 PM 채팅에 **`작업완료`**라고만 입력하면 다음 단계로 이어집니다.

자세한 사용 흐름은 [시작 안내](document/START_HERE.md)를 참고하세요.

---

## 기본 제공 역할 & IT 직무 샘플

기본 7개 역할 외에 `.ai_orchestrator/presets/it_roles.json`과 `deliverable_templates.md`에 **IT 실무 직무 15종(PO, 서비스/게임 기획, UI/UX, SA, FE/BE/모바일/풀스택, 데이터/DBA, DevOps/SRE, 보안, QA, 디버거, 테크니컬 라이터)**과 **표준 산출물 문서 양식**이 함께 제공됩니다.

| 기본 역할 | 설명 | 산출물 |
|---|---|---|
| `PM` (`conductor`) | 총괄 오케스트레이터 · 역할 구성 · 검수 | 작업 요약, 대시보드/인계 관리 |
| [기획자 - Planner](templates/roles/planner.md) | 요구사항 · 흐름 · 완료 조건 정리 | `docs/spec.md` |
| [디자이너 - UI/UX](templates/roles/designer.md) | 화면 구성 · 시안 · 상태/접근성 | `docs/design.md` |
| [아키텍트 - SA](templates/roles/architect.md) | 구조 · 인터페이스 · 구현 순서 | `docs/architecture.md` |
| [개발자 - Dev](templates/roles/developer.md) | 코드 구현 · 빌드/테스트 확인 | 코드 및 검증 결과 |
| [검증자 - QA](templates/roles/verifier.md) | 완료 기준 검증 · 실패 시 재수정 인계 | 확인 결과, `docs/error_log.md` |
| [디버거 - Debug](templates/roles/debugger.md) | 반복 실패 원인 분석 · 최소 수정 | 최소 수정 및 재검증 방법 |

---

## 실행 중인 프로젝트 보기 / 종료하기

```sh
# macOS
zsh ./start.command -list

# Windows
start.bat -list
```
프로젝트 번호를 고른 뒤 **1. 상세 정보**(대시보드 주소·상태 확인) 또는 **2. 종료**를 선택할 수 있습니다.

---

## 개발 및 검증

- 전체 단위 테스트:
  ```sh
  python3 -m unittest discover -s tests -v
  ```
- 배포용 ZIP 패키지 생성 (`dist/oc-kit-<version>.zip`):
  ```sh
  python3 scripts/package_release.py
  ```

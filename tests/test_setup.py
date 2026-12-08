import contextlib
import http.client
import importlib.util
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("initializer", KIT / "scripts/init_project.py")
initializer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(initializer)


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ai-flow-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / "project with spaces"

    def init(self, project_type="flutter", roles=None, on_failure=None):
        with contextlib.redirect_stdout(io.StringIO()):
            initializer.initialize(self.root, project_type, roles or ["conductor", "planner", "developer", "verifier"], on_failure)

    def run_flow(self, *args, env=None):
        return subprocess.run([sys.executable, str(self.root / ".ai_orchestrator/flow.py"), *args],
                              capture_output=True, text=True, cwd=self.temp.name, env=env)

    def test_menu_prepares_conductor_without_asking_for_roles_or_ais(self):
        wrong_path = self.root.with_name("wrong folder")
        result = subprocess.run(
            [sys.executable, str(KIT / "scripts/init_project.py"), "menu"],
            input=f"{wrong_path}\nn\n{self.root}\ny\n",
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"확인한 절대 경로: {self.root}", result.stdout)
        self.assertFalse(wrong_path.exists())
        self.assertNotIn("역할 번호를", result.stdout)
        self.assertNotIn("기획자 담당 AI (예:", result.stdout)
        config = initializer.flow.load_config(self.root)
        self.assertEqual(config["roles"], ["conductor"])
        self.assertEqual(config["project_type"], "general")
        prompts = self.root / ".ai_orchestrator/prompts"
        self.assertTrue((prompts / "planner.md").is_file())
        start_file = self.root / initializer.flow.CONDUCTOR_START
        start_line = f"“{start_file}” 파일을 읽고 PM 역할을 시작해 주세요."
        separator = "============================"
        self.assertEqual([line for line in result.stdout.splitlines() if start_file.name in line], [start_line])
        self.assertIn(f"\n\n{separator}\n\n{start_line}\n\n{separator}\n\n", result.stdout)
        self.assertIn("작업 디렉토리를 연결", result.stdout)
        self.assertNotIn("아래 문구를 지휘자 채팅에 보냅니다.", result.stdout)
        self.assertNotIn("전체 역할:", result.stdout)
        instructions = start_file.read_text()
        self.assertIn(str(self.root), instructions)
        self.assertIn(".ai_orchestrator/prompts/conductor.md", instructions)
        self.assertIn(".ai_orchestrator/prompts/setup_conductor.md", instructions)
        self.assertIn("최신 역할 목록", instructions)
        self.assertIn("‘새 역할 추가’", instructions)
        self.assertNotIn("{{PROJECT_ROOT}}", instructions)
        self.assertEqual(initializer.flow.load_setup(self.root, config)["status"], "PENDING")
        self.assertEqual(initializer.flow.load_state(self.root, config)["status"], "IDLE")
        self.assertEqual(initializer.flow.load_assignments(self.root, config), {})
        self.assertEqual(initializer.installed_version(self.root), initializer.KIT_VERSION)
        self.assertEqual(self.run_flow("doctor").returncode, 0)

    def test_existing_project_menu_confirms_path_and_guides_active_role(self):
        self.init("general", ["planner", "designer"])
        path = self.root / ".ai_orchestrator/state.json"
        state = json.loads(path.read_text())
        state.update(status="ACTIVE", active_role="designer")
        path.write_text(json.dumps(state))
        assignments_path = self.root / ".ai_orchestrator/assignments.json"
        assignments_path.write_text(json.dumps({"planner": "Codex", "designer": "Gemini"}))
        wrong_path = self.root.with_name("missing folder")
        result = subprocess.run(
            [sys.executable, str(KIT / "scripts/init_project.py"), "menu"],
            input=f"{wrong_path}\nn\n{self.root}\ny\n",
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("폴더가 아직 없습니다.", result.stdout)
        self.assertIn("기존 폴더입니다.", result.stdout)
        self.assertIn("이미 등록된 프로젝트입니다.", result.stdout)
        self.assertIn(str(self.root / initializer.flow.CONDUCTOR_START), result.stdout)
        guide = self.run_flow("guide")
        self.assertEqual(guide.returncode, 0)
        self.assertIn("보낼 채팅: Gemini (디자이너 - UI/UX)", guide.stdout)
        self.assertIn("연결된 MCP 또는 파일 도구", guide.stdout)

    def test_existing_project_without_assignments_opens_conductor_setup(self):
        self.init("general", ["conductor", "developer"])
        state_path = self.root / ".ai_orchestrator/state.json"
        original_state = state_path.read_bytes()
        result = subprocess.run(
            [sys.executable, str(KIT / "scripts/init_project.py"), "menu"],
            input=f"{self.root}\ny\n", capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(self.root / initializer.flow.CONDUCTOR_START), result.stdout)
        self.assertEqual(state_path.read_bytes(), original_state)
        config = initializer.flow.load_config(self.root)
        self.assertEqual(config["roles"], ["conductor", "developer"])
        self.assertIsNone(initializer.flow.load_setup(self.root, config))

    def test_work_handoff_waits_until_all_role_connections_are_confirmed(self):
        with contextlib.redirect_stdout(io.StringIO()):
            initializer.initialize(self.root, "general")
        directory = self.root / ".ai_orchestrator"
        config_path = directory / "config.json"
        setup_path = directory / "setup.json"
        state_path = directory / "state.json"
        original_state = state_path.read_bytes()
        config = json.loads(config_path.read_text())
        config["roles"] = ["conductor", "planner"]
        config_path.write_text(json.dumps(config))
        setup = {"status": "PENDING", "role_order_confirmed": True, "confirmed_roles": ["conductor"]}
        setup_path.write_text(json.dumps(setup))
        assignments_path = directory / "assignments.json"
        assignments_path.write_text(json.dumps({"conductor": "현재 지휘자 채팅"}))

        self.assertIn(str(self.root / initializer.flow.CONDUCTOR_START), self.run_flow("guide").stdout)
        self.assertIn("pending_manual", self.run_flow("prompt", "next").stdout)
        setup["status"] = "READY"
        setup_path.write_text(json.dumps(setup))
        self.assertEqual(self.run_flow("guide").returncode, 2)

        setup["confirmed_roles"].append("planner")
        setup_path.write_text(json.dumps(setup))
        self.assertEqual(self.run_flow("guide").returncode, 2)
        assignments_path.write_text(json.dumps({
            "conductor": "현재 지휘자 채팅", "planner": "연결한 기획자 채팅",
        }))
        guide = self.run_flow("guide")
        self.assertEqual(guide.returncode, 0, guide.stderr)
        self.assertIn("보낼 채팅: 현재 지휘자 채팅 (PM)", guide.stdout)
        self.assertIn(str(self.root / initializer.flow.CONDUCTOR_START), guide.stdout)
        self.assertNotIn("setup_conductor.md", guide.stdout)
        self.assertEqual(state_path.read_bytes(), original_state)

    def test_runner_stops_at_web_and_resumes_local_roles(self):
        roles = ["planner", "accessibility", "designer", "developer"]
        self.init("general")
        control = self.root / ".ai_orchestrator"
        config_path = control / "config.json"
        config = json.loads(config_path.read_text())
        config["roles"] = roles
        config["custom_roles"] = {
            "accessibility": {"label": "접근성 검토자", "instructions": "키보드 탐색을 검토하세요."},
        }
        config["routes"] = dict(zip(roles, ("codex", "codex", "web", "codex")))
        config_path.write_text(json.dumps(config))
        (control / "assignments.json").write_text(json.dumps({role: role for role in roles}))
        state_path = control / "state.json"
        state = json.loads(state_path.read_text())
        state.update(status="ACTIVE", active_role="planner", current_task="Make a draft")
        state_path.write_text(json.dumps(state))
        bin_dir = Path(self.temp.name) / "bin"
        bin_dir.mkdir()
        stub = bin_dir / "codex"
        stub.write_text(f"#!{sys.executable}\n" + """import json, os, sys
from pathlib import Path
assert "OPENAI_API_KEY" not in os.environ
if sys.argv[1:3] == ["login", "status"]:
    print("Logged in using ChatGPT")
    sys.exit(0)
assert sys.argv[1] == "exec"
if "--output-last-message" in sys.argv:
    assert "read-only" in sys.argv
    assert "지휘자 검수" in sys.stdin.read()
    path = Path(sys.argv[sys.argv.index("--output-last-message") + 1])
    path.write_text(json.dumps({"approved": not os.getenv("OC_TEST_REJECT"), "summary": "reviewed"}))
    sys.exit(0)
assert "workspace-write" in sys.argv
path = Path(".ai_orchestrator/state.json")
state = json.loads(path.read_text())
role = state["active_role"]
prompt = sys.stdin.read()
assert f"현재 담당은 {role}이다" in prompt
if role == "accessibility":
    assert "키보드 탐색을 검토하세요." in prompt
with Path("calls.txt").open("a") as calls:
    calls.write(role + "\\n")
next_role = {"planner": "accessibility", "accessibility": "designer", "developer": None}[role]
state.update(active_role=next_role, last_updated_by=role, status="ACTIVE" if next_role else "DONE")
path.write_text(json.dumps(state))
""")
        stub.chmod(0o700)
        env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
                   OPENAI_API_KEY="unused-test-value")
        result = self.run_flow("run", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("보낼 채팅: designer", result.stdout)
        self.assertIn("기획자 - Planner(Codex-모델 미확인)에게 일을 넘기겠습니다.", result.stdout)
        self.assertIn("디자이너 - UI/UX(환경 미확인-모델 미확인)에게 일을 넘기겠습니다.", result.stdout)
        self.assertEqual((self.root / "calls.txt").read_text().splitlines(), ["planner", "accessibility"])

        state = json.loads(state_path.read_text())
        state.update(active_role="developer", last_updated_by="designer")
        state_path.write_text(json.dumps(state))
        result = self.run_flow("run", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("작업 완료", result.stdout)
        self.assertEqual((self.root / "calls.txt").read_text().splitlines(),
                         ["planner", "accessibility", "developer"])
        reviews = [json.loads(line) for line in (control / "reviews.jsonl").read_text().splitlines()]
        self.assertEqual([result["role"] for result in reviews], ["planner", "accessibility", "developer"])
        self.assertTrue(all(result["approved"] for result in reviews))

        state.update(status="ACTIVE", active_role="planner", last_updated_by="conductor")
        state_path.write_text(json.dumps(state))
        rejected = self.run_flow("run", env=dict(env, OC_TEST_REJECT="1"))
        self.assertEqual(rejected.returncode, 1, rejected.stderr)
        self.assertEqual(initializer.flow.load_state(self.root)["active_role"], "planner")
        self.assertEqual(initializer.flow.load_state(self.root)["status"], "BLOCKED")
        self.assertEqual((self.root / "calls.txt").read_text().splitlines()[-1], "planner")

    def test_conductor_can_change_future_roles_through_file_request(self):
        self.init("general", ["conductor", "planner", "developer"])
        control = self.root / ".ai_orchestrator"
        state_path = control / "state.json"
        state = json.loads(state_path.read_text())
        state.update(status="ACTIVE", active_role="planner", current_task="Make a draft")
        state_path.write_text(json.dumps(state))
        before = state_path.read_bytes()
        request = {
            "id": "configure-1", "action": "configure",
            "roles": ["conductor", "planner", "designer"],
            "routes": {"planner": "codex", "designer": "web"},
            "web_connected": {"conductor": "현재 지휘자 채팅"},
        }
        (control / "dispatch.json").write_text(json.dumps(request))
        result = self.run_flow("dispatch")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["pending_web"], ["designer"])
        config = initializer.flow.load_config(self.root)
        self.assertEqual(config["roles"], ["conductor", "planner", "designer"])
        self.assertEqual(state_path.read_bytes(), before)
        self.assertEqual(initializer.flow.load_setup(self.root, config)["confirmed_roles"], ["conductor", "planner"])
        (control / "dispatch.json").write_text(json.dumps({
            "id": "configure-2", "action": "configure", "web_connected": {"designer": "Gemini"},
        }))
        self.assertEqual(self.run_flow("dispatch").returncode, 0)
        self.assertEqual(initializer.flow.load_setup(self.root, config)["status"], "READY")

    def test_role_catalog_reports_exact_assignments_and_can_define_without_enabling(self):
        self.init("general", ["conductor", "planner", "designer"])
        control = self.root / ".ai_orchestrator"
        (control / "assignments.json").write_text(json.dumps({"planner": "Antigravity 4 Hydrogen"}))
        setup_path = control / "setup.json"
        state_path = control / "state.json"
        original_state = state_path.read_bytes()
        request = control / "dispatch.json"
        request.write_text(json.dumps({
            "id": "define-role", "action": "configure",
            "custom_roles": {"accessibility": {
                "label": "접근성 검토자", "instructions": "키보드 탐색 검토 결과를 기록한다.",
            }},
        }))
        result = self.run_flow("dispatch")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "DEFINED")
        self.assertFalse(setup_path.exists())
        self.assertEqual(state_path.read_bytes(), original_state)
        catalog = self.run_flow("roles")
        self.assertIn("기획자 - Planner(안티그래비티-모델 미확인) | 채팅: Antigravity 4 Hydrogen", catalog.stdout)
        self.assertIn("연결 대기: PM, 디자이너 - UI/UX", catalog.stdout)
        self.assertIn("전체 역할: PM, 기획자 - Planner, 디자이너 - UI/UX, 아키텍트 - SA, 개발자 - Dev, 검증자 - QA, 디버거 - Debug, 접근성 검토자", catalog.stdout)
        self.assertEqual(self.run_flow("prompt", "accessibility").returncode, 2)
        request.write_text(json.dumps({
            "id": "enable-role", "action": "configure", "roles": ["conductor", "accessibility"],
            "routes": {"accessibility": "web"},
            "web_connected": {"conductor": "현재 지휘자 채팅", "accessibility": "검토 웹 채팅"},
        }))
        self.assertEqual(self.run_flow("dispatch").returncode, 0)
        self.assertIn("키보드 탐색 검토 결과", self.run_flow("prompt", "accessibility").stdout)
        state = json.loads(state_path.read_text())
        state.update(status="ACTIVE", active_role="accessibility", current_task="Review")
        state_path.write_text(json.dumps(state))
        guide = self.run_flow("guide")
        self.assertIn("보낼 채팅: 검토 웹 채팅 (접근성 검토자)", guide.stdout)
        self.assertIn("custom_roles에서 accessibility 역할을 읽고", guide.stdout)

    def test_antigravity_session_metadata_is_separate_from_legacy_manual_route(self):
        self.init("general", ["conductor", "planner", "designer"])
        control = self.root / ".ai_orchestrator"
        config_path = control / "config.json"
        config = json.loads(config_path.read_text())
        config["routes"] = {"planner": "web", "designer": "web"}
        config_path.write_text(json.dumps(config))
        (control / "assignments.json").write_text(json.dumps({
            "conductor": "Codex",
            "planner": "Antigravity · Planner Role Setup and Permissions",
            "designer": "Antigravity · Designer Role Initialization And Setup",
        }))
        state_path = control / "state.json"
        state = json.loads(state_path.read_text())
        state.update(status="ACTIVE", active_role="planner", current_task="Draft")
        state_path.write_text(json.dumps(state))
        before = state_path.read_bytes()
        listing = self.run_flow("roles")
        self.assertEqual(listing.returncode, 0, listing.stderr)
        self.assertIn("기획자 - Planner(안티그래비티-모델 미확인) | 채팅: Planner Role Setup and Permissions", listing.stdout)
        self.assertNotIn("(web)", listing.stdout)
        guide = self.run_flow("run")
        self.assertEqual(guide.returncode, 0, guide.stderr)
        self.assertIn("웹 채팅(MCP) · 짧은 파일 지시", guide.stdout)
        self.assertNotIn("자동 실행:", guide.stdout)
        (control / "dispatch.json").write_text(json.dumps({
            "id": "record-model", "action": "configure",
            "agent_connections": {"planner": {"app": "Antigravity", "model": "네온"}},
        }))
        result = self.run_flow("dispatch")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("기획자 - Planner(안티그래비티-네온)", self.run_flow("roles").stdout)
        self.assertEqual(state_path.read_bytes(), before)
        self.assertEqual(initializer.flow.load_config(self.root)["routes"]["planner"], "web")

    def test_bulk_automatic_routes_preserve_manual_chats_for_restore(self):
        self.init("general", ["conductor", "planner", "designer", "developer"])
        control = self.root / ".ai_orchestrator"
        config_path = control / "config.json"
        config = initializer.flow.load_config(self.root)
        config.update(routes={"planner": "web", "designer": "manual", "developer": "manual"},
                      agent_connections={"planner": {"app": "Antigravity", "model": "네온"}})
        config_path.write_text(json.dumps(config))
        assignments_path = control / "assignments.json"
        assignments = {"conductor": "Codex", "planner": "Antigravity · Planner",
                       "designer": "Antigravity · Designer", "developer": "Gemini"}
        assignments_path.write_text(json.dumps(assignments))
        before = {name: (control / name).read_bytes()
                  for name in ("config.json", "state.json", "assignments.json")}
        request = control / "dispatch.json"
        automatic = {"planner": "auto", "designer": "auto"}
        request.write_text(json.dumps({"id": "without-cli", "action": "configure", "routes": automatic}))
        result = self.run_flow("dispatch", env=dict(os.environ, PATH=""))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Codex CLI를 찾을 수 없습니다", json.loads(result.stdout)["message"])
        self.assertEqual({name: (control / name).read_bytes() for name in before}, before)

        cli = Path(self.temp.name) / "codex"
        cli.write_text(f"#!{sys.executable}\n" + r"""import sys
from pathlib import Path
assert sys.argv[1:] == ["login", "status"]
with Path("login-checks.txt").open("a") as checks:
    checks.write("checked\n")
print("Logged in using ChatGPT")
""")
        cli.chmod(0o700)
        env = dict(os.environ, PATH=self.temp.name)
        request.write_text(json.dumps({
            "id": "preserve-specific-provider", "action": "configure", "routes": automatic,
            "agent_connections": {"planner": {"app": "Antigravity"}},
        }))
        result = self.run_flow("dispatch", env=env)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Antigravity로 직접 보낼 자동 연결이 없습니다", result.stdout)
        self.assertEqual({name: (control / name).read_bytes() for name in before}, before)

        request.write_text(json.dumps({"id": "both-automatic", "action": "configure", "routes": automatic}))
        result = self.run_flow("dispatch", env=env)
        self.assertEqual(result.returncode, 0, result.stdout)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["pending_automatic"], [])
        self.assertEqual(receipt["pending_manual"], [])
        self.assertEqual(receipt["routes"], {"conductor": "manual", "planner": "codex",
                                             "designer": "codex", "developer": "manual"})
        self.assertEqual((self.root / "login-checks.txt").read_text().splitlines(), ["checked"])
        self.assertIn("기획자 - Planner(Codex-모델 미확인)", receipt["overview"])
        self.assertIn("디자이너 - UI/UX(Codex-모델 미확인)", receipt["overview"])
        self.assertEqual(initializer.flow.load_assignments(self.root, initializer.flow.load_config(self.root)),
                         dict(assignments, planner="Codex CLI", designer="Codex CLI"))

        request.write_text(json.dumps({
            "id": "both-manual", "action": "configure", "routes": {"planner": "manual", "designer": "manual"},
        }))
        result = self.run_flow("dispatch", env=dict(os.environ, PATH=""))
        self.assertEqual(result.returncode, 0, result.stdout)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["pending_manual"], [])
        self.assertIn("기획자 - Planner(안티그래비티-네온) | 채팅: Planner | 인계: 웹 채팅(MCP) · 짧은 파일 지시", receipt["overview"])
        self.assertEqual(json.loads(assignments_path.read_text()), assignments)
        self.assertEqual((control / "state.json").read_bytes(), before["state.json"])

    def test_selecting_roles_waits_for_user_chats_even_with_logged_in_cli(self):
        self.init("general", ["conductor"])
        control = self.root / ".ai_orchestrator"
        request = control / "dispatch.json"
        state = (control / "state.json").read_bytes()
        cli = Path(self.temp.name) / "codex"
        cli.write_text(f"#!{sys.executable}\nfrom pathlib import Path\n"
                       "Path('cli-called.txt').touch()\nprint('Logged in using ChatGPT')\n")
        cli.chmod(0o700)
        env = dict(os.environ, PATH=self.temp.name)
        roles = ["planner", "developer", "verifier"]
        request.write_text(json.dumps({
            "id": "new-roles", "action": "configure", "roles": ["conductor", *roles],
            "manual_connected": {"conductor": "현재 지휘자 채팅"},
        }))
        result = self.run_flow("dispatch", env=env)
        self.assertEqual(result.returncode, 0, result.stdout)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["routes"], {"conductor": "manual", **dict.fromkeys(roles, "external")})
        self.assertEqual(initializer.flow.load_assignments(self.root, initializer.flow.load_config(self.root)),
                         {"conductor": "현재 지휘자 채팅"})

        labels = ["기획자 - Planner", "개발자 - Dev", "검증자 - QA"]
        chats = ["Gemini · 기획", "Codex · 개발", "Claude · 검증"]
        details = [{"app": "Gemini", "session": "기획", "model": "테스트 모델"},
                   {"app": "Codex", "session": "개발"}, {"app": "Claude", "session": "검증"}]
        for index, (role, label, detail) in enumerate(zip(roles, labels, details)):
            self.assertEqual(receipt["pending_manual"], roles[index:])
            registration = receipt["next_registration"]
            self.assertEqual(registration["role"], role)
            self.assertIn(str(control / "prompts" / f"{role}.md"), registration["prompt"])
            self.assertIn(f"{label} 준비 완료", registration["prompt"])
            setup = initializer.flow.load_setup(self.root, initializer.flow.load_config(self.root))
            identifier = setup["registration_ids"][role]
            record = initializer.flow.registration_path(self.root, role, identifier)
            self.assertIn(str(record), registration["prompt"])
            data = {"role": role, "registration_id": identifier, "connection": detail}
            record.write_text(json.dumps(data))
            if role == "developer":
                request.write_text(json.dumps({"id": "web-roles", "action": "roles"}))
                result = self.run_flow("dispatch", env=env)
            else:
                result = self.run_flow("roles", "--json", env=env)
            self.assertEqual(result.returncode, 0, result.stdout)
            receipt = json.loads(result.stdout)
            self.assertEqual(receipt["refreshed_roles"], [role])
            self.assertEqual(receipt["refresh_warnings"], [])

        self.assertEqual(receipt["pending_manual"], [])
        self.assertIsNone(receipt["next_registration"])
        self.assertIn("기획자 - Planner(Gemini-테스트 모델) | 채팅: 기획", receipt["overview"])
        self.assertIn("개발자 - Dev(Codex-모델 미확인)", receipt["overview"])
        config = initializer.flow.load_config(self.root)
        self.assertEqual(initializer.flow.load_setup(self.root, config)["status"], "READY")
        self.assertEqual(initializer.flow.load_assignments(self.root, config),
                         {"conductor": "현재 지휘자 채팅", **dict(zip(roles, chats))})
        self.assertFalse((self.root / "cli-called.txt").exists())
        self.assertEqual((control / "state.json").read_bytes(), state)

    def test_refresh_issues_missing_invitation_and_ignores_invalid_or_consumed_records(self):
        self.init("general", ["planner"])
        control = self.root / ".ai_orchestrator"
        setup_path = control / "setup.json"
        setup_path.write_text(json.dumps({
            "status": "PENDING", "role_order_confirmed": True, "confirmed_roles": [],
        }))
        issued = self.run_flow("roles", "--json")
        self.assertEqual(issued.returncode, 0, issued.stderr)
        self.assertIsNotNone(json.loads(issued.stdout)["next_registration"])
        identifier = json.loads(setup_path.read_text())["registration_ids"]["planner"]
        record = initializer.flow.registration_path(self.root, "planner", identifier)
        data = {"role": "planner", "registration_id": identifier, "connection": {}}
        record.write_text(json.dumps(dict(data, role="developer")))
        invalid = self.run_flow("roles", "--json")
        self.assertEqual(invalid.returncode, 0, invalid.stderr)
        self.assertEqual(json.loads(invalid.stdout)["pending_manual"], ["planner"])
        self.assertIn("등록 기록을 읽지 못했습니다", json.loads(invalid.stdout)["refresh_warnings"][0])

        record.write_text(json.dumps(data))
        refreshed = self.run_flow("roles")
        self.assertIn("등록 갱신: 기획자 - Planner", refreshed.stdout)
        self.assertIn("기획자 - Planner(환경 미확인-모델 미확인)", refreshed.stdout)
        saved = {path: path.stat().st_mtime_ns for path in
                 (setup_path, control / "config.json", control / "assignments.json")}
        record.write_text(json.dumps(dict(data, connection={"app": "테스트"})))
        replay = self.run_flow("roles", "--json")
        self.assertEqual(json.loads(replay.stdout)["refreshed_roles"], [])
        self.assertNotIn("테스트", json.loads(replay.stdout)["overview"])
        self.assertEqual({path: path.stat().st_mtime_ns for path in saved}, saved)

    def test_reconnecting_cli_role_returns_registration_for_a_new_chat(self):
        self.init("general", ["planner", "developer"])
        control = self.root / ".ai_orchestrator"
        config = initializer.flow.load_config(self.root)
        config.update(routes={"planner": "codex", "developer": "codex"},
                      manual_fallbacks={"planner": {"assignment": "Gemini · 이전 기획"}},
                      agent_connections={"planner": {"model": "기존 Codex 모델"}})
        (control / "config.json").write_text(json.dumps(config))
        (control / "assignments.json").write_text(json.dumps(dict.fromkeys(config["roles"], "Codex CLI")))
        (control / "dispatch.json").write_text(json.dumps({
            "id": "reconnect-planner", "action": "configure", "routes": {"planner": "external"},
        }))
        result = self.run_flow("dispatch", env=dict(os.environ, PATH=""))
        self.assertEqual(result.returncode, 0, result.stdout)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["pending_manual"], ["planner"])
        self.assertEqual(receipt["next_registration"]["role"], "planner")
        config = initializer.flow.load_config(self.root)
        self.assertNotIn("planner", config["agent_connections"])
        self.assertEqual(config["manual_fallbacks"]["planner"]["assignment"], "Gemini · 이전 기획")
        self.assertEqual(initializer.flow.load_assignments(self.root, config), {"developer": "Codex CLI"})

    def test_missing_developer_waits_for_choice_and_does_not_change_workflow(self):
        self.init("general", ["planner"])
        control = self.root / ".ai_orchestrator"
        config = initializer.flow.load_config(self.root)
        config["routes"] = {"planner": "codex"}
        (control / "config.json").write_text(json.dumps(config))
        (control / "assignments.json").write_text(json.dumps({"planner": "Codex CLI"}))
        state_path = control / "state.json"
        state = json.loads(state_path.read_text())
        state.update(status="ACTIVE", active_role="planner", current_task="Fix storage")
        state_path.write_text(json.dumps(state))
        snapshots = {name: (control / name).read_bytes() for name in ("state.json", "config.json", "assignments.json")}
        request = control / "dispatch.json"
        request.write_text(json.dumps({
            "id": "missing-developer", "action": "run", "role": "planner",
            "task": "Fix storage", "required_roles": ["planner", "developer"],
        }))
        result = self.run_flow("dispatch", env=dict(os.environ, PATH=""))
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["status"], "NEEDS_DECISION")
        self.assertEqual(receipt["missing_roles"], ["developer"])
        self.assertIn("임시 Codex 역할로 진행할까요", receipt["guide"])
        self.assertIn("직접 붙여넣을 프롬프트", receipt["guide"])

        one_off = {"role": "developer", "task": "Fix storage", "instructions": "Fix the write and add a test."}
        request.write_text(json.dumps(dict(one_off, id="manual-developer", action="manual_prompt")))
        manual_result = self.run_flow("dispatch")
        self.assertEqual(manual_result.returncode, 0, manual_result.stderr)
        manual = json.loads(manual_result.stdout)
        self.assertEqual(manual["status"], "MANUAL_PROMPT")
        self.assertIn("개발자 - Dev 채팅에 일을 넘기겠습니다.", manual["announcement"])
        self.assertIn(one_off["instructions"], manual["prompt"])
        self.assertEqual({name: (control / name).read_bytes() for name in snapshots}, snapshots)

        bin_dir = Path(self.temp.name) / "bin"
        bin_dir.mkdir()
        stub = bin_dir / "codex"
        stub.write_text(f"#!{sys.executable}\n" + """import json, sys
from pathlib import Path
if sys.argv[1:3] == ["login", "status"]:
    print("Logged in using ChatGPT")
elif "--output-last-message" in sys.argv:
    assert "Fix the write and add a test." in sys.stdin.read()
    Path(sys.argv[sys.argv.index("--output-last-message") + 1]).write_text(
        json.dumps({"approved": True, "summary": "verified"})
    )
else:
    assert "개발자 - Dev 역할의 일회성 작업" in sys.stdin.read()
    Path("one-off.txt").write_text("done")
    print("See one-off.txt")
""")
        stub.chmod(0o700)
        request.write_text(json.dumps(dict(one_off, id="temporary-developer", action="temporary")))
        local = self.run_flow("dispatch", env=dict(os.environ, PATH=str(bin_dir)))
        self.assertEqual(local.returncode, 0, local.stderr)
        self.assertIn("임시 개발자 - Dev(Codex-모델 미확인)에게 넘기겠습니다.", local.stdout)
        receipt = json.loads((control / "dispatch_result.json").read_text())
        self.assertEqual(receipt["status"], "TEMPORARY_DONE")
        self.assertTrue(receipt["review"]["approved"])
        self.assertEqual((self.root / "one-off.txt").read_text(), "done")
        self.assertEqual({name: (control / name).read_bytes() for name in snapshots}, snapshots)

    def test_upgrade_requires_yes_and_preserves_project_files(self):
        self.init("general")
        control = self.root / ".ai_orchestrator"
        version = control / "version.json"
        version.write_text(json.dumps({"version": "0.9.0"}))
        start_file = self.root / initializer.flow.CONDUCTOR_START
        start_file.unlink()
        role = control / "prompts/conductor.md"
        role.write_text("사용자가 편집한 이전 지휘자 문서")
        handoff = self.root / "docs/handoff.md"
        handoff.write_text("이전 작업 기록")
        before = {name: (control / name).read_bytes() for name in ("state.json", "config.json")}
        command = [sys.executable, str(KIT / "scripts/init_project.py"), "menu"]
        refused = subprocess.run(command, input=f"{self.root}\ny\nn\n", capture_output=True, text=True)
        self.assertEqual(refused.returncode, 0, refused.stderr)
        self.assertEqual(initializer.installed_version(self.root), "0.9.0")
        self.assertFalse(start_file.exists())
        self.assertIn("사용자가 편집한", role.read_text())
        accepted = subprocess.run(command, input=f"{self.root}\ny\ny\n", capture_output=True, text=True)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertIn("업데이트 완료", accepted.stdout)
        self.assertEqual(initializer.installed_version(self.root), initializer.KIT_VERSION)
        self.assertIn(str(start_file), accepted.stdout)
        self.assertIn(str(self.root), start_file.read_text())
        backup, = (control / "backups").glob("*/prompts/conductor.md")
        self.assertEqual(backup.read_text(), "사용자가 편집한 이전 지휘자 문서")
        self.assertIn("dispatch.json", role.read_text())
        self.assertEqual(handoff.read_text(), "이전 작업 기록")
        self.assertEqual({name: (control / name).read_bytes() for name in before}, before)

    def test_upgrade_explains_bridge_and_runner_locks_and_can_retry(self):
        self.init("general")
        control = self.root / ".ai_orchestrator"
        (control / "version.json").write_text(json.dumps({"version": "1.2.0"}))
        command = [sys.executable, str(KIT / "scripts/init_project.py"), "menu"]
        answers = f"{self.root}\ny\ny\n"
        runner = initializer.load_runner()
        for lock, message in (("bridge.lock", "그 터미널에서 Ctrl+C"),
                              ("runner.lock", "로컬 역할 실행 또는 역할 설정")):
            with self.subTest(lock=lock), runner.project_lock(self.root, initializer.CONTROL / lock):
                result = subprocess.run(command, input=answers, capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn(message, result.stderr)
                self.assertEqual(initializer.installed_version(self.root), "1.2.0")
        result = subprocess.run(command, input=answers, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(initializer.installed_version(self.root), initializer.KIT_VERSION)

    def test_upgrade_closes_idle_bridge_that_supports_update_requests(self):
        self.init("general")
        control = self.root / ".ai_orchestrator"
        (control / "version.json").write_text(json.dumps({"version": "1.2.1"}))
        listener = subprocess.Popen(
            [sys.executable, str(control / "flow.py"), "listen"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            marker = control / "bridge.json"
            deadline = time.monotonic() + 5
            while not marker.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertEqual(json.loads(marker.read_text())["upgrade_protocol"], 1)
            command = [sys.executable, str(KIT / "scripts/init_project.py"), "menu"]
            result = subprocess.run(command, input=f"{self.root}\ny\ny\n", capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("작업이 없는 대기 연결에 종료를 요청했습니다.", result.stdout)
            output, error = listener.communicate(timeout=5)
            self.assertEqual(listener.returncode, 0, error)
            self.assertIn("대기 연결을 닫습니다.", output)
            self.assertEqual(initializer.installed_version(self.root), initializer.KIT_VERSION)
        finally:
            if listener.poll() is None:
                listener.terminate()
                listener.communicate(timeout=5)

    def test_launcher_detaches_and_manages_background_connections(self):
        other = self.root.with_name("zz second project")
        projects = (self.root, other)
        registry = Path(self.temp.name) / "connections"
        env = dict(os.environ, OC_KIT_CONNECTIONS_DIR=str(registry))
        launcher = ["zsh", str(KIT / "start.command")]

        def command(args, answers):
            return subprocess.run([*launcher, *args], input=answers, capture_output=True,
                                  text=True, timeout=10, env=env, cwd=self.temp.name)

        def read_bridge(root):
            return json.loads((root / ".ai_orchestrator/bridge.json").read_text())

        def clean_up():
            for root in projects:
                bridge = root / ".ai_orchestrator/bridge.json"
                if bridge.is_file():
                    pid = read_bridge(root).get("pid")
                    if pid and initializer.lock_is_held(root, "bridge.lock"):
                        with contextlib.suppress(ProcessLookupError):
                            os.kill(pid, signal.SIGTERM)

        self.addCleanup(clean_up)
        for root in projects:
            result = command([], f"{root}\ny\n")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("오케스트레이션이 백그라운드에서 실행됩니다.", result.stdout)
            self.assertIn("start.command -list", result.stdout)
            self.assertNotIn("Ctrl+Z", result.stdout)
        detail = command(["-list"], "1\n1\n0\n")
        bridge_info = read_bridge(self.root)
        first_pid = bridge_info["pid"]
        self.assertIn("dashboard_url", bridge_info)
        self.assertIn(f"대시보드: {bridge_info['dashboard_url']}", detail.stdout)
        port = int(bridge_info["dashboard_url"].rsplit(":", 1)[1])
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        conn.request("GET", "/api/state")
        resp = conn.getresponse()
        self.assertEqual(resp.status, 200)
        payload = json.loads(resp.read().decode("utf-8"))
        conn.close()
        self.assertEqual(payload["project_root"], str(self.root))
        self.assertIn(f"1. {self.root} (PID {first_pid})", detail.stdout)
        self.assertIn(f"2. {other} (PID {read_bridge(other)['pid']})", detail.stdout)
        self.assertIn("작업 상태: IDLE", detail.stdout)
        self.assertIn("프로젝트 유형: 일반", detail.stdout)
        self.assertIn("연결 로그:", detail.stdout)

        duplicate = command([], f"{self.root}\ny\n")
        self.assertIn("이미 실행 중입니다.", duplicate.stdout)
        self.assertEqual(read_bridge(self.root)["pid"], first_pid)

        control = self.root / ".ai_orchestrator"
        (control / "dispatch.json").write_text(json.dumps({
            "id": "after-launch", "action": "configure",
            "custom_roles": {"editor": {"label": "편집자", "instructions": "문서를 확인한다."}},
        }))
        receipt = control / "dispatch_result.json"
        deadline = time.monotonic() + 6
        while not receipt.is_file() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(json.loads(receipt.read_text())["status"], "DEFINED")

        cancelled = command(["-list"], "1\n2\nn\n0\n")
        self.assertNotIn("종료했습니다:", cancelled.stdout)
        with initializer.load_runner().project_lock(self.root, initializer.CONTROL / "runner.lock"):
            busy = command(["-list"], "1\n2\ny\n0\n")
            self.assertIn("로컬 역할을 실행 중입니다", busy.stderr)
            self.assertEqual(read_bridge(self.root)["pid"], first_pid)
        stopped = command(["-list"], "1\n2\ny\n1\n2\ny\n")
        for root in projects:
            self.assertIn(f"종료했습니다: {root}", stopped.stdout)
            self.assertEqual(read_bridge(root)["status"], "OFFLINE")
        self.assertIn("실행 중인 오케스트레이션이 없습니다.", stopped.stdout)
        self.assertEqual(initializer.flow.load_state(self.root)["status"], "IDLE")

    def test_new_project_and_self_contained_helper(self):
        self.init()
        state = initializer.flow.load_state(self.root)
        self.assertEqual(state["status"], "IDLE")
        self.assertEqual(state["project_type"], "flutter")
        result = self.run_flow("prompt", "next")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(self.root), result.stdout)
        self.assertIn("PM", result.stdout)
        self.assertIn("1~3개 질문", result.stdout)
        for path in self.root.rglob("*.md"):
            self.assertNotIn("{{PROJECT_", path.read_text(encoding="utf-8"))
        self.assertFalse((self.root / "pubspec.yaml").exists())
        self.assertFalse((self.root / "package.json").exists())

    def test_rerun_preserves_active_state_and_user_content(self):
        self.init()
        path = self.root / ".ai_orchestrator/state.json"
        state = json.loads(path.read_text())
        state.update(status="ACTIVE", active_role="developer", resume_role="verifier",
                     retry_count=1, custom_field={"keep": True})
        path.write_text(json.dumps(state), encoding="utf-8")
        (self.root / ".ai_orchestrator/roles/developer.md").write_text("사용자 수정\n", encoding="utf-8")
        before = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.init()
        after = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_existing_instructions_are_preserved_for_review(self):
        self.root.mkdir()
        existing = self.root / "AGENTS.md"
        existing.write_text("기존 정책\n", encoding="utf-8")
        self.init()
        self.assertEqual(existing.read_text(), "기존 정책\n")
        self.assertTrue((self.root / ".ai_orchestrator/proposed/AGENTS.md").exists())
        prompt = self.run_flow("prompt", "next")
        self.assertIn("병합", prompt.stdout)
        self.assertEqual(self.run_flow("doctor").returncode, 1)

    def test_type_conflict_makes_no_changes(self):
        self.root.mkdir()
        (self.root / "pubspec.yaml").write_text("name: example\n")
        with self.assertRaises(ValueError):
            self.init("web")
        self.assertEqual([p.name for p in self.root.iterdir()], ["pubspec.yaml"])

    def test_reinitialization_cannot_change_project_type(self):
        self.init("web")
        before = (self.root / ".ai_orchestrator/state.json").read_bytes()
        with self.assertRaises(ValueError):
            self.init("flutter")
        self.assertEqual((self.root / ".ai_orchestrator/state.json").read_bytes(), before)

    def test_invalid_state_does_not_get_reset(self):
        self.init()
        path = self.root / ".ai_orchestrator/state.json"
        path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.init()
        self.assertEqual(path.read_text(), "{broken")
        self.assertEqual(self.run_flow("status").returncode, 2)

    def test_symlink_outside_project_is_rejected_before_writes(self):
        self.root.mkdir()
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        (self.root / ".ai_orchestrator").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.init()
        self.assertEqual(list(outside.iterdir()), [])
        self.assertFalse((self.root / ".ai_orchestrator/roles/developer.md").exists())

    def test_parent_file_conflict_is_detected_before_writes(self):
        self.root.mkdir()
        (self.root / "docs").write_text("not a directory")
        with self.assertRaises(ValueError):
            self.init()
        self.assertFalse((self.root / ".ai_orchestrator/roles/developer.md").exists())

    def test_status_routes_first_failure_back_to_developer(self):
        self.init()
        path = self.root / ".ai_orchestrator/state.json"
        state = json.loads(path.read_text())
        state.update(status="ACTIVE", active_role="developer", resume_role="verifier", retry_count=1)
        path.write_text(json.dumps(state))
        prompt = self.run_flow("prompt", "next")
        self.assertIn("재수정 인계", prompt.stdout)
        self.assertIn("retry_count", prompt.stdout)
        self.assertEqual(initializer.flow.load_state(self.root)["retry_count"], 1)
        state.update(active_role="verifier", resume_role=None)
        path.write_text(json.dumps(state))
        self.assertIn("검증자 - QA", self.run_flow("prompt", "next").stdout)

    def test_state_rejects_outside_changed_files(self):
        self.init()
        state = initializer.flow.load_state(self.root)
        for name in ("../secret", "/tmp/outside"):
            state["changed_files"] = [name]
            with self.assertRaises(ValueError):
                initializer.flow.validate_state(state, initializer.flow.load_config(self.root))

    def test_design_only_installs_selected_roles_and_routes_handoff(self):
        self.init("general", ["planner", "designer"])
        roles = self.root / ".ai_orchestrator/roles"
        self.assertIn("designer.md", {p.name for p in roles.iterdir()})
        self.assertEqual(initializer.flow.load_config(self.root)["roles"], ["planner", "designer"])
        self.assertFalse((self.root / "AGENTS.md").exists())
        self.assertEqual(self.run_flow("doctor").returncode, 0)
        self.assertIn("당신은 **기획자 - Planner**", self.run_flow("prompt", "next").stdout)
        self.assertEqual(self.run_flow("prompt", "developer").returncode, 2)
        path = self.root / ".ai_orchestrator/state.json"
        state = json.loads(path.read_text())
        state.update(status="ACTIVE", active_role="designer")
        path.write_text(json.dumps(state))
        self.assertIn("당신은 **디자이너 - UI/UX**", self.run_flow("prompt", "next").stdout)

    def test_debugger_is_an_exception_role(self):
        self.init("general", ["developer", "verifier"], "debugger")
        self.assertIn("당신은 **개발자 - Dev**", self.run_flow("prompt", "next").stdout)
        path = self.root / ".ai_orchestrator/state.json"
        state = json.loads(path.read_text())
        state.update(status="ACTIVE", active_role="debugger", resume_role="verifier",
                     retry_count=2, debugger_attempted=True)
        path.write_text(json.dumps(state))
        self.assertIn("당신은 **디버거 - Debug**", self.run_flow("prompt", "next").stdout)

    def test_reconnecting_external_role_issues_new_registration_and_allows_empty_fields(self):
        self.init("general", ["conductor", "planner", "developer", "verifier"])
        control = self.root / ".ai_orchestrator"
        config = initializer.flow.load_config(self.root)
        config.update(
            routes={"conductor": "manual", "planner": "external", "developer": "external", "verifier": "external"},
            agent_connections={"conductor": {"app": "Antigravity"}, "planner": {"app": "Antigravity"}},
        )
        (control / "config.json").write_text(json.dumps(config))
        (control / "assignments.json").write_text(json.dumps({
            "conductor": "현재 지휘자 채팅",
            "planner": "연결한 기획자 채팅",
            "developer": "연결한 개발자 채팅",
            "verifier": "연결한 검증자 채팅",
        }))
        (control / "setup.json").write_text(json.dumps({
            "status": "READY", "role_order_confirmed": True,
            "confirmed_roles": ["conductor", "planner", "developer", "verifier"],
            "registration_ids": {},
        }))
        (control / "dispatch.json").write_text(json.dumps({
            "id": "reconnect-dev", "action": "configure", "routes": {"developer": "external"},
        }))
        result = self.run_flow("dispatch", env=dict(os.environ, PATH=""))
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["pending_manual"], ["developer"])
        self.assertIsNotNone(receipt["next_registration"])
        self.assertEqual(receipt["next_registration"]["role"], "developer")

        setup = initializer.flow.load_setup(self.root, initializer.flow.load_config(self.root))
        self.assertEqual(setup["status"], "PENDING")
        identifier = setup["registration_ids"]["developer"]
        record = initializer.flow.registration_path(self.root, "developer", identifier)
        record.write_text(json.dumps({
            "role": "developer", "registration_id": identifier,
            "connection": {"app": "ChatGPT", "session": "", "model": None},
        }))
        refreshed = self.run_flow("roles", "--json")
        self.assertEqual(refreshed.returncode, 0, refreshed.stderr)
        refreshed_data = json.loads(refreshed.stdout)
        self.assertEqual(refreshed_data["refreshed_roles"], ["developer"])
        self.assertEqual(refreshed_data["refresh_warnings"], [])
        self.assertEqual(refreshed_data["pending_manual"], [])
        self.assertIn("개발자 - Dev(ChatGPT-모델 미확인)", refreshed_data["overview"])
        updated_config = initializer.flow.load_config(self.root)
        self.assertEqual(updated_config["agent_connections"]["developer"], {"app": "ChatGPT"})
        self.assertEqual(initializer.flow.load_setup(self.root, updated_config)["status"], "READY")

    def test_listen_logs_repeated_invalid_dispatch_error(self):
        self.init("general")
        control = self.root / ".ai_orchestrator"
        (control / "dispatch.json").write_text("{invalid json")
        listener = subprocess.Popen(
            [sys.executable, str(control / "flow.py"), "listen"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            deadline = time.monotonic() + 7
            while time.monotonic() < deadline:
                time.sleep(0.2)
                if listener.poll() is not None:
                    break
            listener.terminate()
            output, error = listener.communicate(timeout=5)
            self.assertIn("PM 요청 처리 오류:", output)
            self.assertEqual(output.count("PM 요청 처리 오류:"), 1)
        finally:
            if listener.poll() is None:
                listener.terminate()
                listener.communicate(timeout=5)

    def test_thread_routes_and_role_profiles_inject_into_prompts_and_dashboard(self):
        self.init("general", ["conductor"])
        control = self.root / ".ai_orchestrator"
        (control / "dispatch.json").write_text(json.dumps({
            "id": "thread-and-persona",
            "action": "configure",
            "roles": ["conductor", "planner", "developer"],
            "routes": {"planner": "thread", "developer": "manual"},
            "manual_connected": {"conductor": "현재 지휘자 채팅", "developer": "웹 채팅 (MCP)"},
            "agent_connections": {
                "planner": {"app": "Antigravity", "model": "flash"},
                "developer": {"app": "Gemini Web"},
            },
            "role_profiles": {
                "planner": "게임 회사 웹기획자 프로세스 중심으로 작성한다.",
                "developer": "PSR 규칙을 준수해 코드와 문서로 출력한다.",
            },
        }))
        result = self.run_flow("dispatch")
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["status"], "CONFIGURED")
        self.assertEqual(receipt["pending_manual"], [])
        self.assertIn("PM 스레드 · 자동 실행", receipt["overview"])
        self.assertIn("웹 채팅(MCP) · 짧은 파일 지시", receipt["overview"])
        self.assertIn("성격: 게임 회사 웹기획자 프로세스 중심으로 작성한다.", receipt["overview"])

        prompt = self.run_flow("prompt", "planner")
        self.assertEqual(prompt.returncode, 0, prompt.stderr)
        self.assertIn("부여된 임무와 성격", prompt.stdout)
        self.assertIn("게임 회사 웹기획자 프로세스 중심으로 작성한다.", prompt.stdout)

        state_path = control / "state.json"
        state = json.loads(state_path.read_text())
        state.update(status="ACTIVE", active_role="developer", current_task="로그인 API 구현")
        state_path.write_text(json.dumps(state))
        sys.path.insert(0, str(control))
        try:
            spec_b = importlib.util.spec_from_file_location("bridge_mod", control / "bridge.py")
            bridge_mod = importlib.util.module_from_spec(spec_b)
            spec_b.loader.exec_module(bridge_mod)
            payload = bridge_mod.dashboard_payload(self.root, initializer.flow)
        finally:
            sys.path.remove(str(control))
        self.assertIn("tasks/developer.md", payload["web_instruction"])
        self.assertIn("docs/handoff.md", payload["web_instruction"])
        self.assertIn("작업완료", payload["web_instruction"])
        task_file = control / "tasks/developer.md"
        self.assertTrue(task_file.is_file())
        self.assertIn("PSR 규칙을 준수해 코드와 문서로 출력한다.", task_file.read_text(encoding="utf-8"))
        self.assertTrue((control / "presets/it_roles.json").is_file())
        self.assertTrue((control / "presets/deliverable_templates.md").is_file())


if __name__ == "__main__":
    unittest.main()

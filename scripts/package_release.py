#!/usr/bin/env python3
"""Package the launcher and templates without copying any project data."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from init_project import KIT_ROOT, KIT_VERSION, flow


def main():
    files = [
        Path("AGENTS.md"),
        Path("CLAUDE.md"),
        Path("README.md"),
        Path("README.en.md"),
        Path("start.bat"),
        Path("start.command"),
        Path("document/START_HERE.md"),
        Path("document/START_HERE.en.md"),
        Path("document/WEB_CHAT_GUIDE.md"),
        Path("document/WEB_CHAT_GUIDE.en.md"),
        Path("scripts/init_project.py"),
        Path("scripts/package_release.py"),
        Path("tests/test_setup.py"),
    ]
    files += [
        Path("templates") / name
        for name in ("AGENTS.md", "CONDUCTOR_START.md", "SETUP.md", "bridge.py", "common.md", "flow.py",
                     "handoff.md", "prompt_header.md", "runner.py",
                     "presets/it_roles.json", "presets/deliverable_templates.md")
    ]
    files += [
        Path("templates/roles") / f"{role}.md"
        for role in (*flow.ROLES, "merge", "setup_conductor")
    ]
    folder = f"oc-kit-{KIT_VERSION}"
    output = KIT_ROOT / "dist" / f"{folder}.zip"
    output.parent.mkdir(exist_ok=True)
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for path in sorted(files):
            source = KIT_ROOT / path
            if source.is_symlink() or not source.resolve().is_relative_to(KIT_ROOT):
                raise ValueError(f"프로그램 폴더 밖의 파일은 배포할 수 없습니다: {path}")
            archive.write(source, Path(folder) / path)
    print(output)


if __name__ == "__main__":
    main()

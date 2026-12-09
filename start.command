#!/bin/zsh
set -eu
LAUNCH_DIR="$PWD"
KIT_DIR="${0:A:h}"
cd "$KIT_DIR"
if ! command -v python3 >/dev/null 2>&1; then
  print 'Python 3.9 이상이 필요합니다. Python 설치 후 다시 실행하세요.'
  read '?Enter를 누르면 종료합니다. '
  exit 1
fi
case "${1:-}" in
  "") exec python3 scripts/init_project.py menu --background --project "$LAUNCH_DIR" ;;
  -list|--list|list) exec python3 scripts/init_project.py list ;;
  -h|--help) print '사용법: zsh ./start.command [-list | 프로젝트경로]' ;;
  -*) print -u2 '사용법: zsh ./start.command [-list | 프로젝트경로]'; exit 2 ;;
  *) exec python3 scripts/init_project.py menu --background --project "$1" ;;
esac

"""설치판 실행 파일(VoltNet.exe)의 시작점. 만드는 법은 packaging/README.md.

소스 실행(python -m netdiag …)과 다른 점은 세 가지뿐이다:
- 명령 없이 실행하면 화면을 띄운다 (바로 가기·더블클릭)
- 창 모드 실행 파일에는 콘솔이 없어 sys.stdout / stderr / stdin 이 None 이다 → 출력은 기록 폴더의 voltnet.log 로
  (마지막 실행분만), 입력은 빈 것으로. 그대로 두면 flush·isatty 같은 호출에서 죽는다
- `--uninstall-cleanup`: 제거 프로그램이 부른다 (아래 uninstall_cleanup)

기록 위치(설치판은 %LOCALAPPDATA%\\netdiag)는 config.py 가 정한다.
"""
import io
import os
import sys

from netdiag.config import user_data_dir

LOG_NAME = "voltnet.log"


def setup_stdio(log_dir=None):
    """None 인 표준 스트림만 채운다 (콘솔에서 실행했으면 그대로)."""
    if sys.stdin is None:
        sys.stdin = io.StringIO()                # os.devnull 은 Windows 에서 isatty() 가 True 라 '물어볼 수 있음'으로 보임
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        log_dir = log_dir or user_data_dir()
        os.makedirs(log_dir, exist_ok=True)
        log = open(os.path.join(log_dir, LOG_NAME), "w", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        log = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = log
    if sys.stderr is None:
        sys.stderr = log


def uninstall_cleanup(is_admin=None, status=None, remove=None):
    """제거할 때: 실험 기능이 등록해 둔 관리자 도우미(작업 스케줄러 작업 + %ProgramData%\\netdiag)를 지운다.
    등록은 앱이 하고(설정의 '권한 창 없이 사용', UAC 1번, taskhelper.install) 제거만 여기서 한다.
    관리자 권한으로 돌 때만 지운다: 권한 없이 제거하는 중에 UAC 창을 따로 띄우지 않는다 (그때는 도우미가 남음).
    기록(%LOCALAPPDATA%\\netdiag)은 건드리지 않는다. 반환: 한 일 (기록용 문자열)."""
    from netdiag.experimental import elevate, taskhelper
    if not (elevate.is_admin() if is_admin is None else is_admin):
        return "skipped: not elevated"
    st = (status or taskhelper.status)()
    if not (st["registered"] or st["files"]):
        return "nothing to remove"
    ok, why = (remove or taskhelper.remove)()
    return "removed" if ok else f"failed: {why}"


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    setup_stdio()
    if argv[:1] == ["--uninstall-cleanup"]:
        print(f"uninstall cleanup: {uninstall_cleanup()}")
        return
    from netdiag.cli import main as cli_main
    cli_main(argv or ["ui"])

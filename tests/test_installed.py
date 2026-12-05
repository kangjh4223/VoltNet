"""설치판(packaging/, netdiag/installed.py): 기록 위치, 콘솔 없는 실행, 제거할 때 관리자 도우미 정리. 실제 설치·제거 X."""
import os
import sys

from netdiag import config, installed
from netdiag.experimental import service


def test_installed_build_keeps_records_out_of_install_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    user = os.path.join(str(tmp_path), "netdiag")
    assert config.default_db_path(frozen=True) == os.path.join(user, "netdiag.db")
    assert config.default_db_path(frozen=False) == os.path.join(config.ROOT, "data", "netdiag.db")   # 소스 실행은 그대로
    assert config.experimental_save_dir(frozen=False) == "reports/experimental"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert service._args("Wi-Fi").save == os.path.join(user, "reports")      # 화면 실험 기록도 설치 폴더 밖


def test_setup_stdio_fills_missing_streams_only(monkeypatch, tmp_path):
    out = sys.stdout
    monkeypatch.setattr(sys, "stdin", None)
    monkeypatch.setattr(sys, "stderr", None)
    installed.setup_stdio(str(tmp_path))
    assert sys.stdout is out and not sys.stdin.isatty()          # 있던 것은 그대로, 없던 입력은 빈 것
    print("오류 한 줄", file=sys.stderr)
    sys.stderr.close()
    assert (tmp_path / installed.LOG_NAME).read_text(encoding="utf-8") == "오류 한 줄\n"


def test_uninstall_cleanup_removes_helper_only_when_elevated():
    calls = []

    def remove():
        calls.append("remove")
        return True, ""
    installed_st = {"registered": True, "files": True}
    assert installed.uninstall_cleanup(False, lambda: installed_st, remove) == "skipped: not elevated"
    assert installed.uninstall_cleanup(True, lambda: {"registered": False, "files": False}, remove) == "nothing to remove"
    assert calls == []                                           # 권한이 없거나 등록된 것이 없으면 아무것도 안 띄움
    assert installed.uninstall_cleanup(True, lambda: {"registered": False, "files": True}, remove) == "removed"
    assert calls == ["remove"]                                   # 반쯤 남은 설치(파일만)도 지움
    assert installed.uninstall_cleanup(True, lambda: installed_st, lambda: (False, "UAC 취소")) == "failed: UAC 취소"


def test_license_check_flags_gpl_only_qt_modules(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "collect_licenses", os.path.join(config.ROOT, "packaging", "collect_licenses.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    plugins = tmp_path / "_internal" / "PySide6" / "plugins"
    plugins.mkdir(parents=True)
    ok = ["Qt6Core.dll", "Qt6Network.dll", "Qt6Svg.dll", "Qt6OpenGL.dll", "QtWidgets.pyd", "plugins/qsvg.dll"]
    bad = ["Qt6VirtualKeyboard.dll", "Qt6Charts.dll", "QtGraphs.pyd", "plugins/qtvirtualkeyboardplugin.dll"]
    for name in ok + bad:
        (plugins.parent / name).write_bytes(b"")
    found = {os.path.basename(f) for f in mod.gpl_only_files(str(tmp_path))}
    assert found == {os.path.basename(b) for b in bad}           # LGPL 모듈은 그대로 두고 GPL 전용만 잡음

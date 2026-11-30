"""모든 테스트 공통: 실험 기능이 사용자 PC 에 남기는 파일(%LOCALAPPDATA%\\netdiag\\...)을 테스트 임시 폴더로 돌린다.
(네트워크 기억 experimental_networks.json, 못 되돌린 설정 experimental_pending.json)"""
import os

import pytest

os.environ.setdefault("NETDIAG_NO_PREFS", "1")     # 테스트는 이 PC 의 화면 설정(어두운 테마 등)을 안 읽음
# 기존 테스트는 규칙 판정을 확인한다 (thresholds.json 은 2026-11-30 부터 kNN). kNN 판정은 tests/test_knn.py 가 따로 확인
os.environ.setdefault("NETDIAG_CLASSIFIER", "rules")


@pytest.fixture(autouse=True)
def _isolate_experimental_files(tmp_path, monkeypatch):
    try:
        from netdiag.experimental import netmemo, pending
    except ImportError:          # 실험 모듈이 없는 브랜치
        return
    monkeypatch.setattr(netmemo, "default_path", lambda: str(tmp_path / "experimental_networks.json"))
    monkeypatch.setattr(pending, "default_path", lambda: str(tmp_path / "experimental_pending.json"))
    # 관리자 작업이 이 PC 에 실제로 설치돼 있어도 테스트가 그걸 찾아 실행(메트릭 변경)하지 않게: '설치 안 됨'으로 시작.
    # 설치된 상태가 필요한 테스트는 스스로 install_dir·task_registered 를 바꾼다
    from netdiag.experimental import taskhelper
    monkeypatch.setattr(taskhelper, "install_dir", lambda: str(tmp_path / "no_install"))
    monkeypatch.setattr(taskhelper, "task_registered", lambda: False)
    monkeypatch.setattr(taskhelper, "request_dir", lambda: str(tmp_path / "helper_req"))
    # 실험 명령이 이 PC 의 실제 메인 DB(진단·기준점 측정 중인지)를 읽지 않게: 없는 경로로. 필요한 테스트는 경로를 직접 넘긴다
    from netdiag.experimental import cause
    _real_main_db_path = cause.main_db_path
    monkeypatch.setattr(cause, "main_db_path",
                        lambda explicit=None, default=None, common_dir=None:
                        _real_main_db_path(explicit, default or str(tmp_path / "no_main.db"),
                                           common_dir if common_dir is not None else str(tmp_path / "no_git")))

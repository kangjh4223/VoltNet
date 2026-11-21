"""모든 테스트 공통: 실험 기능이 사용자 PC 에 남기는 파일(%LOCALAPPDATA%\\netdiag\\...)을 테스트 임시 폴더로 돌린다.
(네트워크 기억 experimental_networks.json, 못 되돌린 설정 experimental_pending.json)"""
import pytest


@pytest.fixture(autouse=True)
def _isolate_experimental_files(tmp_path, monkeypatch):
    try:
        from netdiag.experimental import netmemo, pending
    except ImportError:          # 실험 모듈이 없는 브랜치
        return
    monkeypatch.setattr(netmemo, "default_path", lambda: str(tmp_path / "experimental_networks.json"))
    monkeypatch.setattr(pending, "default_path", lambda: str(tmp_path / "experimental_pending.json"))

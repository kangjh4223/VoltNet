"""회선 문제인데 갈 곳이 없을 때 (12-02): 기억상 후보가 모두 같은 회선이면 내장으로 재기 전에 묻기 (빼지는 않음, 11-21 결정).
화면 흐름(자동 탐색 건너뛰기)은 tests/test_ui_scan.py."""
from netdiag.experimental import cli as xcli
from netdiag.experimental import netmemo


def _memo_with(lines, now=1_000_000.0):
    m = {"salt": "s", "networks": {}}
    for ssid, lid in lines.items():
        netmemo.remember_line(m, ssid, None, lid, "SK", now=now)
    return m


def _t(ssid, connected=False):
    return {"ssid": ssid, "connected": connected, "best": {}}


def test_only_same_line_when_all_known_same():
    m = _memo_with({"A": "cur", "B": "cur"})
    ts = [_t("HOME", True), _t("A"), _t("B")]
    assert xcli.only_same_line(ts, m, "cur", now=1_000_100) == ["A", "B"]
    assert xcli.line_memo_split(ts, m, "cur", now=1_000_100) == (["A", "B"], [], [])


def test_only_same_line_none_if_other_or_unknown_or_stale():
    m = _memo_with({"A": "cur", "B": "other"})
    assert xcli.only_same_line([_t("A"), _t("B")], m, "cur", now=1_000_100) is None       # 다른 회선이 있음
    assert xcli.only_same_line([_t("A"), _t("C")], m, "cur", now=1_000_100) is None       # 모르는 후보
    old = 1_000_000 + netmemo.LINE_TTL + 1
    assert xcli.only_same_line([_t("A")], m, "cur", now=old) is None                     # 기억이 오래됨
    assert xcli.only_same_line([_t("A")], m, None, now=1_000_100) is None                # 지금 회선 모름
    assert xcli.only_same_line([_t("HOME", True)], m, "cur", now=1_000_100) is None      # 후보 없음

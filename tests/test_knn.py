"""kNN 판정 (2026-11-30, 판정 규칙 -> kNN). analysis/knn.py 순수 함수 + Analyzer 연결 + 모델 파일."""
import json
import math
import os

import pytest

from netdiag import knn_model
from netdiag.analysis import knn
from netdiag.analysis.analyzer import Analyzer
from netdiag.analysis.rules import DISCONNECTED, NORMAL
from netdiag.config import ROOT, load_config
from netdiag.models import PingResult, SlowSample, WindowData

MODEL_PATH = os.path.join(ROOT, "config", "knn_model.json")


def tiny_model():
    """지표 2개(공유기 RTT·내 기기 트래픽), 단계 3개짜리 모델."""
    return {"metrics": ["gw_rtt_p90", "bg_mbps"], "weights": [1.0, 1.0], "k": 1, "clip": 10.0,
            "mean": [0.0, 0.0], "std": [1.0, 1.0], "labels": ["정상", "내 트래픽 포화"],
            "x": [[0.0, 0.1], [0.05, 0.0], [0.1, 3.0]], "step": [0, 0, 1], "step_label": {0: 0, 1: 1}}


def test_relative_transform():
    assert knn.relative("gw_rtt_p90", 9.0, 4.0) == pytest.approx(math.log(10 / 5))
    assert knn.relative("gw_loss_pct", 5.0, 1.0) == 4.0
    assert knn.relative("rssi_med", -70.0, -55.0) == 15.0        # 평소보다 약할수록 큼
    assert knn.relative("rx_rate_med", 300.0, 1200.0) == pytest.approx(math.log(0.25))
    assert knn.relative("bg_mbps", 7.0, None) == 3.0              # log2(1+7), 기준 대비 아님
    assert knn.relative("dns_med", 10.0, None) is None             # 기준점 값이 없으면 모름
    assert knn.relative("rx_rate_med", 0.0, 1200.0) is None


def test_masked_metrics():
    m = knn.masked_metrics({"gw": True, "ext": False, "isp": False})
    assert "ext_rtt_p90" in m and "isp_dns_med" in m and "gw_rtt_p90" not in m


def test_cosine_distance_partial():
    w = [1.0, 1.0, 1.0]
    assert knn.cosine_distance([1, 0, None], [1, 0, 5], w, 3.0) == pytest.approx(0.0)
    assert knn.cosine_distance([1, None, None], [1, 2, 3], w, 3.0) == math.inf      # 공통 칸 무게 1/3 < 절반
    assert knn.cosine_distance([1, 0, 0], [-1, 0, 0], w, 3.0) == pytest.approx(2.0)
    assert knn.cosine_distance([0, 0, 0], [1, 1, 1], w, 3.0) == 1.0


def test_classify_step_neighbors_and_exclude():
    m = tiny_model()
    lab, shares = knn.classify(m, [0.1, 2.5])
    assert lab == "내 트래픽 포화" and shares["내 트래픽 포화"] == 1.0
    lab, _ = knn.classify(m, [0.1, 2.5], exclude_step=1)
    assert lab == "정상"


def test_confidence_levels():
    assert knn.confidence(0.9, None) == "높음"
    assert knn.confidence(0.7, None) == "보통"
    assert knn.confidence(0.5, {"confidence": {"high": 0.8, "medium": 0.4}}) == "보통"


def test_attach_fallback_when_model_missing(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("NETDIAG_CLASSIFIER", raising=False)
    cfg = knn_model.attach({"classifier": "knn", "knn": {"model": "none.json"}}, str(tmp_path))
    assert cfg["classifier"] == "rules" and "error" in cfg["knn"] and knn_model.MODEL_KEY not in cfg


def test_env_override(monkeypatch):
    monkeypatch.setenv("NETDIAG_CLASSIFIER", "rules")
    assert load_config()["classifier"] == "rules"


@pytest.mark.skipif(not os.path.exists(MODEL_PATH), reason="모델 파일 없음")
def test_model_file_and_session_config(monkeypatch, tmp_path):
    monkeypatch.setenv("NETDIAG_CLASSIFIER", "knn")
    cfg = load_config()
    model = cfg[knn_model.MODEL_KEY]
    assert cfg["classifier"] == "knn" and len(cfg["knn"]["model_sha256"]) == 64
    assert model["k"] == 7 and len(model["metrics"]) == 16 and len(model["x"]) == len(model["step"])
    raw = open(MODEL_PATH, encoding="utf-8").read()
    assert "ssid" not in raw.lower()                                # Wi-Fi 이름 안 넣음
    # 세션 설정에는 모델 본체를 저장하지 않음 (해시만)
    from netdiag.storage.db import Storage
    st = Storage(str(tmp_path / "t.db"))
    sid = st.create_session("diagnosis", cfg)
    saved = json.loads(st.get_session(sid)["config_json"])
    assert knn_model.MODEL_KEY not in saved and saved["knn"]["model_sha256"] == cfg["knn"]["model_sha256"]


def _window(gw_ms, signal_pct=95, bg=None, gw_loss=False):
    gw = [PingResult("gw", i, i, None if gw_loss else gw_ms) for i in range(1, 61)]
    ext = [PingResult("ext", i, i, 40.0) for i in range(1, 61)]
    slow = [SlowSample(ts=i * 5, connected=True, rssi_dbm=-39, signal_pct=signal_pct, rx_rate_mbps=1201,
                       dns_ms=15, dns_ok=True, tcp_ms=38, tcp_ok=True) for i in range(12)]
    return WindowData(0, 60, gw=gw, ext=ext, slow=slow)


BASE = {"gw_rtt_p90": {"median": 3.0, "p90": 4.0}, "gw_loss_pct": {"median": 0.0, "p90": 0.0},
        "gw_jitter": {"median": 0.5, "p90": 1.0}, "ext_rtt_p90": {"median": 40.0, "p90": 45.0},
        "ext_loss_pct": {"median": 0.0, "p90": 0.0}, "rssi_med": {"median": -52.5, "p90": -52.0},
        "dns_med": {"median": 15.0, "p90": 20.0}, "dns_fail_pct": {"median": 0.0, "p90": 0.0},
        "tcp_med": {"median": 38.0, "p90": 45.0}, "bg_mbps": {"median": 0.1, "p90": 0.2},
        "rx_rate_med": {"median": 1201.0, "p90": 1201.0}}


@pytest.mark.skipif(not os.path.exists(MODEL_PATH), reason="모델 파일 없음")
def test_analyzer_uses_knn(monkeypatch):
    monkeypatch.setenv("NETDIAG_CLASSIFIER", "knn")
    cfg = {**load_config(), "warmup_sec": 0}
    an = Analyzer(cfg, BASE, {"gw": True, "ext": True})
    r = an.step(_window(3.0), 60)                       # 평소 그대로
    assert r.raw.label == NORMAL and "knn" in r.raw.detail
    an = Analyzer(cfg, BASE, {"gw": True, "ext": True})
    r = an.step(_window(3.0, signal_pct=50), 60)        # 신호만 크게 약해짐 (-75dBm)
    assert r.raw.label == "신호 약함" and r.raw.detail["knn"]["rule"] == "신호 약함"
    assert r.raw.confidence in ("높음", "보통", "낮음")


@pytest.mark.skipif(not os.path.exists(MODEL_PATH), reason="모델 파일 없음")
def test_disconnect_stays_rule(monkeypatch):
    monkeypatch.setenv("NETDIAG_CLASSIFIER", "knn")
    cfg = {**load_config(), "warmup_sec": 0}
    an = Analyzer(cfg, BASE, {"gw": True, "ext": True})
    r = an.step(_window(3.0, gw_loss=True), 60)         # 공유기 ping 모두 실패
    assert r.raw.label == DISCONNECTED and "knn" not in r.raw.detail

"""VPN 감시 정확도 보고서: 판(판정 기준 태그)마다 따로 센다 (12-03)."""
import argparse
import json

from netdiag.experimental import vpn_exp_report as vr


def _rec(tag, kinds_by_step, step_sec=200, base_done=120.0):
    polls, steps, t = [], [], 0.0
    for i, (expected, kinds) in enumerate(kinds_by_step):
        steps.append({"i": i, "scenario": f"s{expected}", "expected": expected, "start": t, "end": t + step_sec,
                      "repro": {"ok": True}})
        polls += [{"t": t + 5 * (j + 1), "step": i, "kind": k} for j, k in enumerate(kinds)]
        t += step_sec
    return {"base_done": base_done, "steps": steps, "polls": polls, "freeze": {"tag": tag, "note": f"{tag} 와 같음"}}


def test_build_splits_by_tag():
    recs = [("vpn-exp-1.json", _rec("vpnwatch-v1", [("normal", ["normal"] * 39), ("line", ["line"] * 39)])),
            ("vpn-exp-2.json", _rec("vpnwatch-v2", [("normal", ["normal"] * 39), ("own_traffic", ["own_traffic"] * 39)]))]
    lines, rows = vr.build(recs, "src")
    md = "\n".join(lines)
    assert "## 상황별: vpnwatch-v1" in md and "## 상황별: vpnwatch-v2" in md
    v1 = md.split("## 상황별: vpnwatch-v1")[1].split("## 상황별: vpnwatch-v2")[0]
    assert "내 사용량" not in v1                                         # 2판 결과가 1판 표에 섞이지 않음
    assert {r["tag"] for r in rows} == {"vpnwatch-v1", "vpnwatch-v2"}


def test_command_uses_new_report(tmp_path):
    from netdiag.experimental.cli import add_parsers
    parser = argparse.ArgumentParser()
    add_parsers(parser.add_subparsers(dest="cmd"))
    (tmp_path / "vpn-exp-1.json").write_text(json.dumps(_rec("vpnwatch-v2", [("normal", ["normal"] * 39)])), encoding="utf-8")
    args = parser.parse_args(["wifi-vpn-exp-report", "--src", str(tmp_path), "--out", str(tmp_path)])
    assert args.func is vr.cmd_report
    args.func(args)
    assert "**vpnwatch-v2 합계**" in (tmp_path / "summary.md").read_text(encoding="utf-8")

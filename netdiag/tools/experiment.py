"""실험 모드: 계획(plan) 파일대로 단계별로 안내하고, 정답 라벨을 자동으로 기록한다.

손으로 label/end 를 치다가 빠뜨리는 일을 막기 위한 것.

plan 파일 (JSON)
  {"name": "home_basic", "description": "...",
   "steps": [{"scenario": "normal", "expected": "정상", "sec": 180, "instruction": "..."}, ...]}
  steps 목록만 있어도 된다. expected 는 판정 8가지(rules.LABELS) 중 하나 (재현 확인 기준도 이것).
  repro(선택): 재현 확인 종류 (weak_signal | own_traffic | other_traffic | none). 없으면 기대 판정으로 정한다.
  accept(선택): 정답으로 칠 판정 목록. "판정" 또는 "판정+상세플래그"(예: "정상+weak_signal").
  정답은 '원인을 알아챘는가' 기준이다. 재현 조건은 판정 규칙과 독립적으로 정한다 (순환 평가 방지).

흐름
  진단 시작 -> 단계마다 안내 -> 사용자가 안내대로 상황을 만든 뒤 Enter -> 라벨 시작
  -> sec 초 동안 진행 상황 표시 -> 라벨 끝 -> 다음 단계 안내 ... -> 진단 종료 -> 정확도 표
  Enter 를 기다리는 동안(자리 이동 등)은 라벨이 없어서 평가에 들어가지 않는다.

재현 확인: 단계가 끝나면 그 단계 안의 원래 측정값으로 60초 윈도우 지표를 다시 계산해(판정과 같은
window_stats, 같은 rssi_source) 상황이 재현됐는지 정하고 ground_truth.repro 에 저장한다
(analysis/reproduction.py). '재현 실패' 단계는 전체 정확도에서 뺀다. 판정 결과는 보지 않는다.

평가: 실시간 판정(window_results)을 라벨과 비교한다. 단계 시작 직후 settle 초(기본 = 윈도우 60초 +
히스테리시스 5초x3 = 75초)는 윈도우가 아직 이전 상황을 담고 있으므로 뺀다. 라벨 자체는 단계 전체를 저장한다.
"""
import json
import os
import re
import subprocess
import time
from collections import namedtuple
from dataclasses import dataclass

from netdiag.analysis import reproduction
from netdiag.analysis.rules import LABELS
from netdiag.analysis.stats import stats_options, window_stats
from netdiag.config import ROOT
from netdiag.engine import DIAGNOSIS as DIAGNOSING
from netdiag.pipeline.window import iter_windows
from netdiag.tools.replay import accuracy, label_tuples, session_baseline, validate_accept

WindowVerdict = namedtuple("WindowVerdict", "ts verdict detail")


@dataclass
class Step:
    scenario: str
    expected: str
    sec: float
    instruction: str = ""
    accept: list = None        # 허용 판정 목록 (예: ["신호 약함", "정상+weak_signal"]). 없으면 expected 하나
    repro: str = None          # 재현 확인 종류 (weak_signal | own_traffic | other_traffic | none). 없으면 기대 판정으로


def load_plan(path):
    """-> (이름, 설명, [Step]). 잘못된 파일이면 ValueError (한국어 메시지)."""
    with open(path, encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"JSON 형식이 잘못되었습니다 ({e.lineno}번째 줄).") from None
    if isinstance(data, list):
        data = {"steps": data}
    name = data.get("name") or os.path.splitext(os.path.basename(path))[0]
    steps = []
    for i, s in enumerate(data.get("steps") or [], 1):
        try:
            step = Step(str(s["scenario"]), str(s["expected"]), float(s["sec"]), str(s.get("instruction", "")))
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"{i}번째 단계에 scenario, expected, sec 가 모두 있어야 합니다.") from None
        if step.expected not in LABELS:
            raise ValueError(f"{i}번째 단계의 기대 판정 '{step.expected}' 는 다음 중 하나여야 합니다: {', '.join(LABELS)}")
        if s.get("accept") is not None:
            if not isinstance(s["accept"], list) or not s["accept"]:
                raise ValueError(f"{i}번째 단계의 accept 는 판정 목록이어야 합니다.")
            try:
                step.accept = [validate_accept(str(t)) for t in s["accept"]]
            except ValueError as e:
                raise ValueError(f"{i}번째 단계: {e}") from None
        if s.get("repro") is not None:
            try:
                step.repro = reproduction.kind_for(step.expected, str(s["repro"]))
            except ValueError as e:
                raise ValueError(f"{i}번째 단계: {e}") from None
        if step.sec <= 0:
            raise ValueError(f"{i}번째 단계의 sec 는 0보다 커야 합니다.")
        steps.append(step)
    if not steps:
        raise ValueError("계획에 단계(steps)가 없습니다.")
    return name, data.get("description", ""), steps


# 동결 대상 (docs/dev-notes.md 동결 규칙). 동결 실험(2차·3차 …)은 이 파일들이 그 차수의 동결 태그와 같아야 한다.
# 차수 -> 동결 태그. 기준값을 고치면 새 태그를 달고 다음 차수로 새 실험을 한다 (이전 차수 결과는 그대로 보고).
# v3 = 측정을 Windows API 로 (판정·기준값은 v2). 4차 세션을 하기 전에 v4(내 트래픽 포화 조건 넓힘)를 더해서
# 4차 = config-v4. v3 는 측정값 나란히 비교로만 확인한 중간 버전 (따로 실험 안 함)
# 2026-11-26 사용자 결정: 4차 세션을 하기 전에 v5(통신사 구간 측정 + '회선 문제'·'DNS 문제' 위치 상세)를 더해서 4차 = config-v5.
# v4 도 v3 처럼 실험 없이 거친 중간 버전 (v4 의 '내 트래픽 포화' 변경은 v5 실험에서 같이 평가)
# 2026-11-30 사용자 결정: 판정을 규칙 -> kNN 으로 바꾼 것은 config-v6 (v5 = 규칙 판정 + 통신사 구간 측정, 그대로).
# v6 은 새 측정 없이 오프라인 평가(교차 검증·8:2·학습에 안 쓴 예전 세션)로 보고. 실시간 실험을 하면 5차 = config-v6
FREEZE_TAGS = {2: "config-v1", 3: "config-v2", 4: "config-v5", 5: "config-v6"}
CURRENT_PHASE = 5                        # 지금 코드가 해당하는 동결 차수 (kNN 판정 = v6)
FREEZE_TAG = FREEZE_TAGS[CURRENT_PHASE]
FROZEN_PATHS = ("netdiag/analysis", "config/thresholds.json", "netdiag/probes", "netdiag/baseline",
                "netdiag/tools/replay.py", "config/knn_model.json", "netdiag/knn_model.py")   # v6: kNN 모델·읽기


def phase_note(phase, tag=None, commit=None):
    """sessions.note 에 남길 실험 차수 표시 ('2차(config-v1) @ 커밋'). report.py 가 이 문자열로 차수를 나눈다."""
    if phase >= 2:
        return f"{phase}차({tag or FREEZE_TAGS[phase]})" + (f" @ {commit}" if commit else "")
    return "1차(조정용)"


def session_phase(note):
    """sessions.note -> 차수. '2차(config-v1)' 같은 동결 실험 표시가 있으면 그 숫자, 없으면 1(조정용)."""
    m = re.search(r"([2-9])차\(", note or "")
    return int(m.group(1)) if m else 1


def freeze_status(tag=FREEZE_TAG, run=subprocess.run):
    """-> (같은지 True/False/None(확인 불가), 지금 커밋, 설명). 작업 폴더의 고치지 않은 변경도 포함해 비교한다."""
    def git(*a):
        return run(["git", "-C", ROOT, *a], capture_output=True, text=True, timeout=15)
    try:
        head = git("rev-parse", "--short", "HEAD")
        if head.returncode != 0:
            return None, None, "git 저장소가 아니어서 동결 여부를 확인할 수 없습니다."
        commit = head.stdout.strip()
        if git("rev-parse", "--verify", "--quiet", f"{tag}^{{commit}}").returncode != 0:
            return None, commit, f"동결 태그 {tag} 가 없습니다."
        diff = git("diff", "--name-only", tag, "--", *FROZEN_PATHS)
        changed = [x for x in diff.stdout.splitlines() if x.strip()]
        if changed:
            return False, commit, f"{tag} 이후 동결 대상 파일이 바뀌었습니다: {', '.join(changed)}"
        return True, commit, f"동결 대상 파일이 {tag} 와 같습니다."
    except (OSError, subprocess.SubprocessError):
        return None, None, "git 을 실행할 수 없어서 동결 여부를 확인할 수 없습니다."


def phase2_condition(baseline, ssid):
    """동결 실험(2차·3차)을 시작해도 되는지. -> None(된다) 또는 막는 이유.

    동결 실험 결과는 '그 Wi-Fi 의 평소 상태(기준)'와 비교한 판정이어야 한다. 다른 Wi-Fi 에서 잰 기준이나
    일반 기준값으로 돌린 세션은 실험 조건 위반이라 보고서에서 빠지므로, 시작 전에 막는다 (세션 26·27 같은 경우).
    """
    if not ssid:
        return "Wi-Fi 에 연결되어 있지 않아요. Wi-Fi 에 연결한 뒤 다시 시작하세요."
    if baseline is None:
        return (f"지금 Wi-Fi({ssid})에서 잰 기준이 없습니다. 동결 실험은 기준과 비교해야 해서, "
                "먼저 baseline --name <이름> 으로 10분 기준을 측정하세요.")
    if baseline.get("ssid") and baseline["ssid"] != ssid:
        return (f"기준 '{baseline['name']}' 은 다른 Wi-Fi({baseline['ssid']})에서 잰 기준입니다. 지금 Wi-Fi 는 {ssid} 입니다. "
                "같은 Wi-Fi 의 기준으로만 동결 실험을 할 수 있습니다 (기준 목록: python -m netdiag list).")
    return None


def auto_settle(cfg):
    """상황이 바뀐 뒤 판정이 따라오기까지 걸리는 시간: 윈도우 + 히스테리시스."""
    return cfg["window_sec"] + cfg["step_sec"] * cfg["hysteresis_n"]


def live_accuracy_rows(storage, session_id, settle_sec=0):
    """실시간 판정과 정답 라벨 비교 -> replay.accuracy 와 같은 형식의 표 (재현 여부 포함)."""
    results = [WindowVerdict(ts, v, (detail or {}) if raw == v else {})
               for ts, v, raw, detail in storage.get_window_verdicts(session_id)]
    return accuracy(results, label_tuples(storage, session_id, settle_sec))


def recheck_session(storage, session_id, cfg):
    """세션의 모든 정답 구간을 지금 설정으로 다시 재현 확인한다 (측정 방식을 고친 뒤 예전 실험을 다시 볼 때).
    -> [(라벨 id, 상태, 근거)]"""
    return [(l["id"], *check_step(storage, session_id, l["id"], cfg)) for l in storage.get_labels(session_id)]


def check_step(storage, session_id, label_id, cfg):
    """정답 구간 하나의 상황 재현 여부를 측정값으로 확인해 ground_truth 에 저장한다. -> (상태, 근거)

    단계 안의 측정값만으로 윈도우를 만들고(판정과 같은 window_stats·rssi_source), 윈도우 전체가 단계 안에
    들어가는 것(끝 시각 >= 시작 + window_sec)의 지표 중앙값을 쓴다. 단계가 윈도우보다 짧으면 있는 윈도우를 다 쓴다.
    저장된 판정(window_results)은 읽지 않으므로, 측정 방식을 고친 뒤 예전 세션을 다시 확인할 수도 있다.
    """
    lab = storage.get_label(label_id)
    start, end = lab["start_ts"], lab["end_ts"]
    items = [x for x in storage.load_items(session_id) if start <= x.ts <= end]
    opts = stats_options(cfg)
    windows = [(t, window_stats(w, **opts))
               for t, w in iter_windows(items, cfg["window_sec"], cfg["step_sec"], start=start, end=end)]
    stats_list = [s for t, s in windows if t >= start + cfg["window_sec"] - 1e-9] or [s for _, s in windows]
    base, avail = session_baseline(storage, storage.get_session(session_id))
    status, note = reproduction.check(lab["expected"], reproduction.summarize(stats_list), base, cfg, avail,
                                      kind=lab.get("repro_check"))
    storage.set_label_repro(label_id, status, note)
    return status, note


def fmt_duration(sec):
    sec = int(round(sec))
    m, s = divmod(sec, 60)
    if m and s:
        return f"{m}분 {s}초"
    return f"{m}분" if m else f"{s}초"


def banner(i, n, step):
    line = "═" * 70
    expect = " 또는 ".join(a.replace("+weak_signal", " (신호 약함 경고)").replace("+busy", " (사용 중)")
                          for a in step.accept) if step.accept else step.expected
    out = ["", line, f"  ▶ {i}/{n}단계  ·  {fmt_duration(step.sec)}  ·  기대 판정: {expect}", ""]
    for para in (step.instruction or "안내 문구가 없습니다.").split("\n"):
        out.append(f"    {para}")
    out += ["", line]
    return "\n".join(out)


class ExperimentRunner:
    """단계 진행만 맡는다 (출력·입력·시계를 바꿔 끼울 수 있어서 실제 시간 없이 테스트할 수 있다).

    engine 에 필요한 것: state, label_start(scenario, expected, note, accept, repro_check), label_end(), set_sim_scenario(name)
    """
    PROGRESS_EVERY = 15.0

    def __init__(self, engine, name, steps, *, sim=False, ask=input, say=print,
                 clock=time.monotonic, sleep=time.sleep, status=None, on_step_end=None):
        """on_step_end(label_id, i, step) -> 보여 줄 문장 또는 None (재현 확인용)."""
        self.engine, self.name, self.steps, self.sim = engine, name, steps, sim
        self.ask, self.say, self.clock, self.sleep = ask, say, clock, sleep
        self.status = status or (lambda: "")
        self.on_step_end = on_step_end
        self.active = None          # 진행 중인 (번호, Step)
        self.completed = 0

    def run(self):
        """True = 모든 단계를 마침, False = 중간에 그만둠 (q, 입력 끝, 진단이 멈춤)."""
        n = len(self.steps)
        try:
            for i, step in enumerate(self.steps, 1):
                self.say(banner(i, n, step))
                try:
                    ans = self.ask("  안내대로 준비됐으면 Enter 를 누르세요 (그만하려면 q): ")
                except EOFError:
                    ans = "q"
                if ans.strip().lower() == "q" or self.engine.state != DIAGNOSING:
                    return False
                if self.sim:
                    try:
                        self.engine.set_sim_scenario(step.scenario)
                    except ValueError as e:
                        self.say(f"  (시뮬레이션) {e}")
                self.engine.label_start(step.scenario, step.expected, note=f"{self.name} {i}/{n}",
                                        accept=step.accept, repro_check=step.repro)
                self.active = (i, step)
                self.say(f"  ● {i}/{n}단계 시작 · 정답 라벨 기록 중 ({step.expected})")
                if not self._wait(i, n, step):
                    self.say("  진단이 멈춰서 실험을 끝냅니다.")
                    return False
                self.completed = i
                self.say(f"  ✔ {i}/{n}단계 끝")
                self._close()
            return True
        finally:
            if self.active:                 # 중간에 멈춰도 진행한 구간은 기록하고 재현도 확인
                self._close()

    def _close(self):
        i, step = self.active
        self.active = None
        label_id = self.engine.label_end()
        if self.on_step_end and label_id is not None:
            msg = self.on_step_end(label_id, i, step)
            if msg:
                self.say(msg)

    def _wait(self, i, n, step):
        end = self.clock() + step.sec
        next_report = self.clock() + self.PROGRESS_EVERY
        while True:
            now = self.clock()
            if now >= end - 1e-9:
                return True
            if self.engine.state != DIAGNOSING:
                return False
            if now >= next_report:
                left = int(round(end - now))
                self.say(f"  [{i}/{n} {step.expected}] {left // 60}:{left % 60:02d} 남음 · {self.status()}")
                next_report += self.PROGRESS_EVERY
            self.sleep(min(1.0, end - now))

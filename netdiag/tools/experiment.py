"""실험 모드: 계획(plan) 파일대로 단계별로 안내하고, 정답 라벨을 자동으로 기록한다.

손으로 label/end 를 치다가 빠뜨리는 일을 막기 위한 것.

plan 파일 (JSON)
  {"name": "home_basic", "description": "...",
   "steps": [{"scenario": "normal", "expected": "정상", "sec": 180, "instruction": "..."}, ...]}
  steps 목록만 있어도 된다. expected 는 판정 8가지(rules.LABELS) 중 하나.

흐름
  진단 시작 -> 단계마다 안내 -> 사용자가 안내대로 상황을 만든 뒤 Enter -> 라벨 시작
  -> sec 초 동안 진행 상황 표시 -> 라벨 끝 -> 다음 단계 안내 ... -> 진단 종료 -> 정확도 표
  Enter 를 기다리는 동안(자리 이동 등)은 라벨이 없어서 평가에 들어가지 않는다.

평가: 실시간 판정(window_results)을 라벨과 비교한다. 단계 시작 직후 settle 초(기본 = 윈도우 60초 +
히스테리시스 5초x3 = 75초)는 윈도우가 아직 이전 상황을 담고 있으므로 뺀다. 라벨 자체는 단계 전체를 저장한다.
"""
import json
import os
import time
from collections import namedtuple
from dataclasses import dataclass

from netdiag.analysis.rules import LABELS
from netdiag.engine import DIAGNOSIS as DIAGNOSING
from netdiag.tools.replay import accuracy

WindowVerdict = namedtuple("WindowVerdict", "ts verdict")


@dataclass
class Step:
    scenario: str
    expected: str
    sec: float
    instruction: str = ""


def load_plan(path):
    """-> (이름, 설명, [Step]). 잘못된 파일이면 ValueError (한국어 메시지)."""
    with open(path, encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"JSON 형식이 잘못됐어요 ({e.lineno}번째 줄).") from None
    if isinstance(data, list):
        data = {"steps": data}
    name = data.get("name") or os.path.splitext(os.path.basename(path))[0]
    steps = []
    for i, s in enumerate(data.get("steps") or [], 1):
        try:
            step = Step(str(s["scenario"]), str(s["expected"]), float(s["sec"]), str(s.get("instruction", "")))
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"{i}번째 단계에 scenario, expected, sec 가 모두 있어야 해요.") from None
        if step.expected not in LABELS:
            raise ValueError(f"{i}번째 단계의 기대 판정 '{step.expected}' 는 다음 중 하나여야 해요: {', '.join(LABELS)}")
        if step.sec <= 0:
            raise ValueError(f"{i}번째 단계의 sec 는 0보다 커야 해요.")
        steps.append(step)
    if not steps:
        raise ValueError("계획에 단계(steps)가 없어요.")
    return name, data.get("description", ""), steps


def auto_settle(cfg):
    """상황이 바뀐 뒤 판정이 따라오기까지 걸리는 시간: 윈도우 + 히스테리시스."""
    return cfg["window_sec"] + cfg["step_sec"] * cfg["hysteresis_n"]


def live_accuracy_rows(storage, session_id, settle_sec=0):
    """실시간 판정과 정답 라벨 비교 -> replay.accuracy 와 같은 형식의 표."""
    results = [WindowVerdict(ts, v) for ts, v in storage.get_window_verdicts(session_id)]
    labels = [(l["start_ts"] + settle_sec, l["end_ts"], l["scenario"], l["expected"])
              for l in storage.get_labels(session_id)]
    return accuracy(results, labels)


def fmt_duration(sec):
    sec = int(round(sec))
    m, s = divmod(sec, 60)
    if m and s:
        return f"{m}분 {s}초"
    return f"{m}분" if m else f"{s}초"


def banner(i, n, step):
    line = "═" * 70
    out = ["", line, f"  ▶ {i}/{n}단계  ·  {fmt_duration(step.sec)}  ·  기대 판정: {step.expected}", ""]
    for para in (step.instruction or "안내 문구가 없어요.").split("\n"):
        out.append(f"    {para}")
    out += ["", line]
    return "\n".join(out)


class ExperimentRunner:
    """단계 진행만 맡는다 (출력·입력·시계를 바꿔 끼울 수 있어서 실제 시간 없이 테스트할 수 있다).

    engine 에 필요한 것: state, label_start(scenario, expected, note), label_end(), set_sim_scenario(name)
    """
    PROGRESS_EVERY = 15.0

    def __init__(self, engine, name, steps, *, sim=False, ask=input, say=print,
                 clock=time.monotonic, sleep=time.sleep, status=None):
        self.engine, self.name, self.steps, self.sim = engine, name, steps, sim
        self.ask, self.say, self.clock, self.sleep = ask, say, clock, sleep
        self.status = status or (lambda: "")
        self.active = None          # 진행 중인 (번호, Step)
        self.completed = 0

    def run(self):
        """True = 모든 단계를 마침, False = 중간에 그만둠 (q, 입력 끝, 진단이 멈춤)."""
        n = len(self.steps)
        try:
            for i, step in enumerate(self.steps, 1):
                self.say(banner(i, n, step))
                try:
                    ans = self.ask("  안내대로 준비됐으면 Enter 를 눌러 주세요 (그만하려면 q): ")
                except EOFError:
                    ans = "q"
                if ans.strip().lower() == "q" or self.engine.state != DIAGNOSING:
                    return False
                if self.sim:
                    try:
                        self.engine.set_sim_scenario(step.scenario)
                    except ValueError as e:
                        self.say(f"  (시뮬레이션) {e}")
                self.engine.label_start(step.scenario, step.expected, note=f"{self.name} {i}/{n}")
                self.active = (i, step)
                self.say(f"  ● {i}/{n}단계 시작 · 정답 라벨 기록 중 ({step.expected})")
                if not self._wait(i, n, step):
                    self.say("  진단이 멈춰서 실험을 끝낼게요.")
                    return False
                self.engine.label_end()
                self.active = None
                self.completed = i
                self.say(f"  ✔ {i}/{n}단계 끝")
            return True
        finally:
            if self.active:                 # 중간에 멈춰도 진행한 구간은 기록
                self.engine.label_end()
                self.active = None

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

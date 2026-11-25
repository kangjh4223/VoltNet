"""슬라이딩 윈도우.

실시간 진단, 기준 통계 계산, 재생(replay) 실험이 모두 이 클래스를 거친다.
그래서 세 경우의 판정 결과가 같은 코드로 만들어진다.
"""
from collections import deque

from netdiag.models import PingResult, SlowSample, TrafficSample, WindowData


class WindowBuilder:
    def __init__(self, window_sec):
        self.window_sec = window_sec
        self._gw = deque()
        self._ext = deque()
        self._slow = deque()
        self._traffic = deque()
        self._isp = deque()
        self._peer = deque()

    def reset(self):
        for d in (self._gw, self._ext, self._slow, self._traffic, self._isp, self._peer):
            d.clear()

    def add(self, item):
        if isinstance(item, PingResult):
            if item.target.startswith("peer:"):
                self._peer.append(item)
            else:
                {"gw": self._gw, "isp": self._isp}.get(item.target, self._ext).append(item)
        elif isinstance(item, SlowSample):
            self._slow.append(item)
        elif isinstance(item, TrafficSample):
            self._traffic.append(item)
        else:
            raise TypeError(f"unknown item: {item!r}")

    def snapshot(self, now):
        """now 기준 최근 window_sec 초의 데이터. 오래된 것은 버린다."""
        start = now - self.window_sec
        for d in (self._gw, self._ext, self._slow, self._traffic, self._isp, self._peer):
            while d and d[0].ts <= start:
                d.popleft()
        upto = lambda d: [x for x in d if x.ts <= now]
        return WindowData(start=start, end=now, gw=upto(self._gw), ext=upto(self._ext),
                          slow=upto(self._slow), traffic=upto(self._traffic), isp=upto(self._isp),
                          peer=upto(self._peer))


def iter_windows(items, window_sec, step_sec, start=None, end=None):
    """저장된 측정값(시간순 아닌 섞인 목록도 가능)을 받아 step_sec마다 윈도우를 만든다.

    기준 통계 계산과 재생 실험에서 쓴다. (now, WindowData)를 차례로 돌려준다.
    """
    items = sorted(items, key=lambda x: x.ts)
    if not items:
        return
    start = items[0].ts if start is None else start
    end = items[-1].ts if end is None else end
    wb = WindowBuilder(window_sec)
    i = 0
    t = start + step_sec
    while t <= end + 1e-9:
        while i < len(items) and items[i].ts <= t:
            wb.add(items[i])
            i += 1
        yield t, wb.snapshot(t)
        t += step_sec

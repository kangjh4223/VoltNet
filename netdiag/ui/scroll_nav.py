"""오른쪽 화면을 끝까지 내린 뒤 휠을 더 굴리면 다음 칸을 끌어올림 (2026-11-25 사용자).

왼쪽 바와 같은 순서(홈 → 진단 → 탐색 → 기준점), 위로 굴리면 이전 칸.
처음엔 '끝에서 세 칸 더 굴리면 넘어감 + 안내 표시'였는데 너무 흔하다고 해서 (사용자) 끌기 방식으로:
  - 끝에서 굴린 만큼 다음 화면이 따라 올라옴 (휠 한 칸 = 화면 높이의 STEP). 떠나는 화면은 흐려지고 들어오는 화면은 선명해짐
  - 휠을 RELEASE 초 멈추면 '놓은 것': COMMIT(1/4) 이상 넘어왔으면 끝까지 넘어가고(이때는 RELEASE_GO 초만 기다림), 아니면 제자리로
  - 반대로 굴리면 도로 내려감. AUTO(45%) 넘게 끌면 기다리지 않고 바로 넘어감
  - 화면은 휠 칸마다 뚝뚝 끊지 않고 GLIDE_MS 동안 부드럽게 따라감 (main_window)
  - 끝에 닿는 순간의 관성으로 끌리지 않게: 스크롤이 움직이고 SETTLE 초 안의 휠은 무시. 넘어간 뒤 COOLDOWN 초는 다시 안 끌림
OverscrollDrag 는 Qt 없는 순수 로직 (시각을 받아서 계산, 테스트)."""

NOTCH = 120                   # 휠 한 칸 (Qt angleDelta)


class OverscrollDrag:
    # 11-25 사용자 조절: 너무 안 넘어감 → 한 칸 0.11 → 0.16, 기준 1/3 → 1/4 (두 칸이면 넘어감),
    # 천천히 굴리면 칸 사이에 돌아감 → 손 뗀 판단 0.18 → 0.35초
    STEP, COMMIT = 0.16, 1 / 4
    RELEASE, SETTLE, COOLDOWN = 0.35, 0.25, 0.6
    # 11-25 사용자: 천천히 굴리면 거의 흐려진 채로 멈췄다가 확 넘어감 (넘어갈 만큼 끌었는데도 0.35초를 기다려서)
    # → 넘어갈 만큼(COMMIT) 끌었으면 RELEASE_GO 초만, AUTO 넘게 끌면 기다리지 않고 바로 넘어감
    RELEASE_GO, AUTO = 0.15, 0.45

    def __init__(self):
        self.t, self.dir, self.last = 0.0, 0, -1e9
        self.last_moved, self.cool_until = -1e9, -1e9

    @property
    def active(self):
        return self.dir != 0

    def moved(self, now):
        """화면이 실제로 스크롤됨 (끝이 아님): 잠깐은 끝에서 굴려도 끌지 않음."""
        if not self.active:
            self.last_moved = now

    def push(self, direction, delta, now):
        """끝에서 굴림. direction 1 = 아래(다음 칸), -1 = 위(이전 칸), delta = 굴린 양(양수).
        반환 (진행 0~1, 이번에 끌기 시작했는지) 또는 무시하면 None. 끌던 방향과 반대로 굴리면 도로 내려감."""
        if not self.active:
            if now < self.cool_until or now - self.last_moved < self.SETTLE:
                return None
            self.dir, self.t = direction, 0.0
            started = True
        else:
            started = False
        amount = abs(delta) / NOTCH * self.STEP
        self.t = max(0.0, min(1.0, self.t + (amount if direction == self.dir else -amount)))
        self.last = now
        return self.t, started

    def release_after(self):
        """휠이 이만큼 멈추면 '놓음' (넘어갈 만큼 끌었으면 짧게)."""
        return self.RELEASE_GO if self.t >= self.COMMIT else self.RELEASE

    def released(self, now):
        return self.active and now - self.last >= self.release_after()

    def auto(self):
        """이만큼 끌었으면 놓기를 기다리지 않고 바로 넘어감."""
        return self.t >= self.AUTO

    def commit(self):
        """놓았을 때 넘어갈지 (끝까지 끌었으면 바로)."""
        return self.t >= self.COMMIT

    def finish(self, now, committed):
        self.dir, self.t = 0, 0.0
        if committed:
            self.cool_until = now + self.COOLDOWN

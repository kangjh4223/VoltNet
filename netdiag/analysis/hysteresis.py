"""판정이 경계값에서 깜빡이지 않게: 같은 판정이 n번 연속 나와야 확정 판정을 바꾼다."""


class Hysteresis:
    def __init__(self, n):
        self.n = n
        self.reset()

    def reset(self):
        self.confirmed = None
        self._candidate = None
        self._count = 0

    def update(self, label):
        """-> (확정 판정, 바뀌었는지, 이전 확정 판정)"""
        prev = self.confirmed
        if label == self.confirmed:
            self._candidate, self._count = None, 0
            return self.confirmed, False, prev

        if label == self._candidate:
            self._count += 1
        else:
            self._candidate, self._count = label, 1

        # 첫 판정이 '정상'이면 바로 확정 (문제 판정만 신중하게)
        first_normal = self.confirmed is None and label == "정상"
        if self._count >= self.n or first_normal:
            self.confirmed = label
            self._candidate, self._count = None, 0
            return self.confirmed, True, prev
        return self.confirmed, False, prev

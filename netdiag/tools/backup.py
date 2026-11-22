"""DB 백업: `python -m netdiag backup --to <폴더>` → <폴더>/netdiag_YYYYMMDD_HHMMSS.db

실험 기록(특히 2차 세션)은 다시 만들 수 없어서 USB·클라우드 폴더로 자주 복사해 둔다.
파일을 그냥 복사하면 WAL 모드에서 아직 합쳐지지 않은 내용(-wal 파일)이 빠질 수 있어서 SQLite 백업 API 를 쓴다
(측정 중이어도 일관된 사본). 원본은 읽기 전용으로 열고, 사본은 무결성 검사 후 세션·측정값 개수를 돌려준다.
"""
import os
import sqlite3
import time


def backup_db(src_path, dest_dir, now=None):
    """사본 경로와 요약 dict 를 돌려준다. 같은 이름이 있으면 덮어쓰지 않고 _2, _3 을 붙인다."""
    if not os.path.exists(src_path):
        raise FileNotFoundError(f"DB 파일이 없습니다: {src_path}")
    os.makedirs(dest_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(time.time() if now is None else now))
    dest = os.path.join(dest_dir, f"netdiag_{stamp}.db")
    n = 2
    while os.path.exists(dest):
        dest = os.path.join(dest_dir, f"netdiag_{stamp}_{n}.db")
        n += 1
    src = sqlite3.connect(f"file:{os.path.abspath(src_path)}?mode=ro", uri=True)
    try:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
            check = dst.execute("PRAGMA integrity_check").fetchone()[0]
            counts = {t: dst.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                      for t in ("baselines", "sessions", "ping_results", "window_results", "ground_truth")}
        finally:
            dst.close()
    finally:
        src.close()
    return dest, {"integrity": check, "bytes": os.path.getsize(dest), **counts}

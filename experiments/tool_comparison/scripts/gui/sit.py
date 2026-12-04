"""화면 캡처용: 상황 하나 만들기/되돌리기. run_trials.py 의 apply/restore 그대로.
python sit.py dns|disconnect|own_traffic   (own_traffic 은 Ctrl+C 나 --sec 끝까지 다운로드 유지)
python sit.py restore
"""
import sys, time
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import run_trials as rt  # noqa: E402

cond = sys.argv[1]
sec = int(sys.argv[2]) if len(sys.argv) > 2 else 0
if cond == "restore":
    rt.restore()
    print("recovered", rt.wait_recovered())
else:
    rt.apply(cond)
    print("applied", cond, flush=True)
    if cond == "own_traffic":       # 다운로드 스레드가 이 프로세스에 있어서 유지해야 함
        try:
            time.sleep(sec or 3600)
        finally:
            rt.restore()

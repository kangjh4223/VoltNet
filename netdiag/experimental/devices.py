"""드라이버가 없는 USB 장치 (실험 기능, 2026-11-23 사용자 요청). 순수 함수만.

외장 Wi-Fi 어댑터를 꽂았는데 드라이버가 없으면 Wi-Fi 목록(WLAN API)에는 아예 안 뜨고 장치 관리자에만 '알 수 없는 장치'로 보인다
(11-23 실기: AR9271 칩 어댑터가 'UB91', 상태 오류, 종류 없음, USB\\VID_0CF3&PID_9271). 그래서 '인식 안 됨'만 보여 주면
사용자는 이유를 모른다 → 이런 장치가 있으면 이름·제조사와 함께 드라이버를 설치하라고 안내한다.
드라이버 설치용 가상 CD 로 먼저 잡히는 어댑터(상태 정상)는 여기서 못 찾는다.
"""
import re

# USB 제조사 번호(VID) → 이름 (무선 어댑터에 흔한 것만. 드라이버를 찾을 때 검색어로 쓰라고)
VENDORS = {"0CF3": "Qualcomm Atheros", "168C": "Qualcomm Atheros", "0BDA": "Realtek", "148F": "Ralink(MediaTek)",
           "0E8D": "MediaTek", "2357": "TP-Link", "7392": "Edimax", "0846": "Netgear", "2001": "D-Link",
           "07D1": "D-Link", "050D": "Belkin", "13B1": "Linksys", "8087": "Intel", "0B05": "ASUS", "2C4E": "Mercusys",
           "2604": "Tenda", "0411": "Buffalo", "1737": "Linksys", "083A": "Accton", "04BB": "I-O DATA"}


def parse_devices(lines):
    """'상태|종류|이름|InstanceId' 줄들(probe_live.driverless_usb 의 PowerShell 출력) → 드라이버 없는 USB 장치
    [{name, vendor, vid_pid}]. USB 로 꽂힌 것(USB\\VID_…)만, 상태가 OK 가 아니고 종류가 없거나 네트워크인 것만."""
    out, seen = [], set()
    for line in lines:
        parts = line.strip().split("|")
        if len(parts) < 4:
            continue
        status, cls, name, iid = (p.strip() for p in parts[:4])
        m = re.match(r"USB\\VID_([0-9A-F]{4})&PID_([0-9A-F]{4})", iid, re.I)
        if not m or status.upper() == "OK" or cls not in ("", "Net"):
            continue
        vid, pid = m.group(1).upper(), m.group(2).upper()
        key = (vid, pid)
        if key in seen:
            continue
        seen.add(key)
        out.append({"name": name or "알 수 없는 장치", "vendor": VENDORS.get(vid), "vid_pid": f"{vid}:{pid}"})
    return out


def problem_text(devices):
    """설정 화면·알림 문구 (없으면 '')."""
    if not devices:
        return ""
    names = ", ".join(d["name"] + (f" ({d['vendor']})" if d.get("vendor") else "") for d in devices[:3])
    return (f"드라이버가 없는 USB 장치가 꽂혀 있습니다: {names}. "
            "Wi-Fi 어댑터라면 제조사 드라이버를 설치하세요.")

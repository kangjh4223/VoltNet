"""비콘/프로브 응답의 정보 요소(IE) 파서 (순수 함수).

연결하지 않고 알 수 있는 것:
  - BSS Load (id 11): 접속 기기 수, 채널 사용률 (공유기가 알려 줄 때만)
  - HT/VHT/HE 능력·운용 정보: Wi-Fi 규격(n/ac/ax), 채널 폭, 안테나 수(공간 스트림) → 최대 속도 추정
"""
import struct

# 최대 MCS, short GI 기준 1 스트림 속도(Mbps). 실제 속도는 이보다 훨씬 낮지만 '공유기 능력' 비교용
RATE_PER_STREAM = {
    "n": {20: 72.2, 40: 150.0},
    "ac": {20: 86.7, 40: 200.0, 80: 433.3, 160: 866.7},
    "ax": {20: 143.4, 40: 286.8, 80: 600.5, 160: 1201.0},
}
LEGACY_RATE = 54.0


def iter_ies(blob):
    """(id, data) 목록. 길이가 잘린 IE 는 버린다."""
    i, n = 0, len(blob)
    while i + 2 <= n:
        eid, ln = blob[i], blob[i + 1]
        if i + 2 + ln > n:
            break
        yield eid, bytes(blob[i + 2:i + 2 + ln])
        i += 2 + ln


def _streams_from_mcs_map(m):
    """VHT/HE MCS 맵(16비트, 스트림마다 2비트, 3 = 지원 안 함) -> 스트림 수."""
    return sum(1 for k in range(8) if (m >> (2 * k)) & 0x3 != 0x3)


def _vht_op_width(ch_width, ccfs0, ccfs1):
    if ch_width == 0:
        return None                      # 20/40 → HT 운용 정보가 정함
    if ch_width in (2, 3):               # 예전 표기: 160, 80+80
        return 160
    if ccfs1 and abs(ccfs1 - ccfs0) == 8:
        return 160
    if ccfs1 and abs(ccfs1 - ccfs0) > 16:
        return 160                       # 80+80 은 160 과 같은 속도로 본다
    return 80


def parse_ies(blob, band=None):
    """IE 바이트 -> dict.

    keys: ssid, station_count, channel_util_pct, standard(n/ac/ax/legacy), width_mhz, streams, max_rate_mbps
    값을 모르면 None.
    """
    out = {"ssid": None, "station_count": None, "channel_util_pct": None}
    ht = vht = he = False
    width = 20
    streams = None
    ht_width = vht_width = he6_width = None
    for eid, d in iter_ies(blob):
        if eid == 0:
            out["ssid"] = d.decode("utf-8", errors="replace")
        elif eid == 11 and len(d) >= 3:
            out["station_count"] = struct.unpack_from("<H", d, 0)[0]
            out["channel_util_pct"] = round(d[2] * 100 / 255, 1)
        elif eid == 45 and len(d) >= 7:
            ht = True
            s = sum(1 for b in d[3:7] if b)
            if s and not streams:
                streams = s
        elif eid == 61 and len(d) >= 2:
            ht = True
            offset, any_width = d[1] & 0x3, (d[1] >> 2) & 0x1
            ht_width = 40 if offset in (1, 3) and any_width else 20
        elif eid == 191 and len(d) >= 6:
            vht = True
            s = _streams_from_mcs_map(struct.unpack_from("<H", d, 4)[0])
            if s:
                streams = s
        elif eid == 192 and len(d) >= 3:
            vht = True
            vht_width = _vht_op_width(d[0], d[1], d[2])
        elif eid == 255 and d:
            ext = d[0]
            if ext == 35 and len(d) >= 1 + 6 + 11 + 2:      # HE 능력
                he = True
                s = _streams_from_mcs_map(struct.unpack_from("<H", d, 18)[0])
                if s:
                    streams = s
            elif ext == 36 and len(d) >= 1 + 3 + 1 + 2:     # HE 운용
                he = True
                params = d[1] | (d[2] << 8) | (d[3] << 16)
                pos = 1 + 3 + 1 + 2
                if params & (1 << 14):                      # VHT 운용 정보 있음
                    if len(d) >= pos + 3:
                        vht_width = _vht_op_width(d[pos], d[pos + 1], d[pos + 2]) or vht_width
                    pos += 3
                if params & (1 << 15):                      # co-hosted BSS
                    pos += 1
                if params & (1 << 17) and len(d) >= pos + 5:  # 6GHz 운용 정보
                    he6_width = {0: 20, 1: 40, 2: 80, 3: 160}[d[pos + 1] & 0x3]
    for w in (ht_width, vht_width, he6_width):
        if w:
            width = w
    if band == "2.4":
        width = min(width, 40)
    standard = "ax" if he else "ac" if vht else "n" if ht else "legacy"
    out.update(standard=standard, width_mhz=width, streams=streams)
    out["max_rate_mbps"] = max_rate(standard, width, streams)
    return out


def max_rate(standard, width, streams, client_streams=2):
    """공유기 능력과 노트북 안테나 수(기본 2)로 본 이론 최대 속도."""
    if standard == "legacy":
        return LEGACY_RATE
    table = RATE_PER_STREAM[standard]
    per = table.get(width) or table[max(w for w in table if w <= width)]
    return round(per * min(streams or 1, client_streams), 1)

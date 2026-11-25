-- 기준 비교 네트워크 진단 - SQLite 스키마 (9개 테이블)
-- 시간은 모두 Unix epoch 밀리초(INTEGER).

PRAGMA foreign_keys = ON;

-- 1. 기준: '도서관-오후-평일' 하나. 같은 이름으로 다시 측정하면 이전 세션은 삭제된다.
CREATE TABLE IF NOT EXISTS baselines (
    id            INTEGER PRIMARY KEY,
    name          TEXT    NOT NULL UNIQUE,
    place         TEXT    NOT NULL,
    time_slot     TEXT    NOT NULL CHECK (time_slot IN ('새벽','오전','오후','저녁')),
    day_type      TEXT    NOT NULL CHECK (day_type IN ('평일','주말')),
    ssid          TEXT,
    gw_ping_ok    INTEGER NOT NULL DEFAULT 1,   -- 0: 이 네트워크는 공유기 ping이 막혀 있음
    ext_ping_ok   INTEGER NOT NULL DEFAULT 1,
    ext_target    TEXT    NOT NULL DEFAULT '8.8.8.8',  -- 기준 측정에 쓴 외부 ping 대상 (진단도 이걸로)
    isp_target    TEXT,                         -- config-v5: 통신사 구간 대상 (통신사 DNS·통신사 입구, 진단도 이걸로)
    isp_kind      TEXT,                         -- 'dns' | 'known_dns' | 'hop'
    isp_ping_ok   INTEGER NOT NULL DEFAULT 1,
    hidden        INTEGER NOT NULL DEFAULT 0,   -- 1: 사용자가 목록에서 지움 (측정값·통계·진단 세션 연결은 그대로)
    favorite      INTEGER NOT NULL DEFAULT 0,   -- 1: 즐겨찾기 (시작 화면 표에서 맨 위, 보이는 순서에만 씀)
    created_at    INTEGER NOT NULL,
    updated_at    INTEGER NOT NULL
);

-- 2. 세션: 기준 측정 10분 한 번, 또는 진단 한 번
CREATE TABLE IF NOT EXISTS sessions (
    id            INTEGER PRIMARY KEY,
    kind          TEXT    NOT NULL CHECK (kind IN ('baseline','diagnosis')),
    baseline_id   INTEGER REFERENCES baselines(id) ON DELETE SET NULL,
                  -- baseline: 성공하면 연결됨 / diagnosis: 비교에 쓴 기준 (NULL = 일반 기준값)
    config_json   TEXT    NOT NULL,             -- 이 세션에 쓴 판정 기준값 (재현용)
    started_at    INTEGER NOT NULL,
    ended_at      INTEGER,
    status        TEXT    NOT NULL DEFAULT 'running'
                  CHECK (status IN ('running','completed','aborted','rejected')),
    place         TEXT,
    ssid          TEXT,
    bssid         TEXT,
    band          TEXT,
    channel       INTEGER,
    gateway_ip    TEXT,
    dns_server    TEXT,
    interface     TEXT,
    gw_ping_ok    INTEGER,
    ext_ping_ok   INTEGER,
    ext_target    TEXT    DEFAULT '8.8.8.8',    -- 외부 ping 대상 (도중에 바뀌면 바뀐 대상, 경위는 note)
    isp_target    TEXT,                         -- config-v5: 통신사 구간 대상 (측정 시작 뒤 정해지면 기록)
    isp_kind      TEXT,
    isp_ping_ok   INTEGER,
    peer_targets  TEXT,                         -- 다른 통신사 DNS 'KT=168.126.63.1,LG유플러스=164.124.101.2'
    note          TEXT
);
CREATE INDEX IF NOT EXISTS idx_sessions_baseline ON sessions(baseline_id, kind);

-- 3. ping 응답 하나하나 (1초 칸에 맞추지 않음)
CREATE TABLE IF NOT EXISTS ping_results (
    session_id    INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    target        TEXT    NOT NULL CHECK (target IN ('gw','ext')),
    seq           INTEGER NOT NULL,
    ts            INTEGER NOT NULL,
    rtt_ms        REAL,                         -- NULL = 손실
    PRIMARY KEY (session_id, target, seq)
) WITHOUT ROWID;

-- 4. 5초 측정 (Wi-Fi, DNS, TCP)
CREATE TABLE IF NOT EXISTS slow_samples (
    session_id    INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    ts            INTEGER NOT NULL,
    connected     INTEGER,
    ssid          TEXT,
    bssid         TEXT,
    channel       INTEGER,
    band          TEXT,
    rssi_dbm      REAL,
    signal_pct    INTEGER,
    rssi_source   TEXT,
    rx_rate_mbps  REAL,
    tx_rate_mbps  REAL,
    dns_ms        REAL,
    dns_ok        INTEGER,
    tcp_ms        REAL,
    tcp_ok        INTEGER,
    isp_dns_ms    REAL,                         -- config-v5: 통신사 DNS 에 직접 질의
    isp_dns_ok    INTEGER,
    PRIMARY KEY (session_id, ts)
) WITHOUT ROWID;

-- 3-2. 통신사 구간 ping 응답 하나하나 (config-v5). ping_results 의 대상 제약(gw, ext)을 바꾸려면 표를 다시 만들어야
--      해서 (기존 측정 DB 를 건드림) 따로 둔다
CREATE TABLE IF NOT EXISTS isp_ping_results (
    session_id    INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    seq           INTEGER NOT NULL,
    ts            INTEGER NOT NULL,
    rtt_ms        REAL,                         -- NULL = 손실
    PRIMARY KEY (session_id, seq)
) WITHOUT ROWID;

-- 3-3. 다른 통신사 DNS ping (5초 간격, 국내 다른 통신사와의 연결 기준점. 측정·저장만)
CREATE TABLE IF NOT EXISTS peer_ping_results (
    session_id    INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    peer          TEXT    NOT NULL,             -- 통신사 이름 ('KT', 'LG유플러스', 'SK브로드밴드')
    seq           INTEGER NOT NULL,
    ts            INTEGER NOT NULL,
    rtt_ms        REAL,                         -- NULL = 손실
    PRIMARY KEY (session_id, peer, seq)
) WITHOUT ROWID;

-- 5. 1초 트래픽 (기본 인터페이스만)
CREATE TABLE IF NOT EXISTS traffic_samples (
    session_id    INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    ts            INTEGER NOT NULL,
    rx_kbps       REAL,
    tx_kbps       REAL,
    PRIMARY KEY (session_id, ts)
) WITHOUT ROWID;

-- 6. 기준 통계 (윈도우 지표들의 분포)
CREATE TABLE IF NOT EXISTS baseline_stats (
    baseline_id   INTEGER NOT NULL REFERENCES baselines(id) ON DELETE CASCADE,
    metric        TEXT    NOT NULL,
    n             INTEGER NOT NULL,
    median        REAL,
    p10           REAL,
    p90           REAL,
    max           REAL,
    computed_at   INTEGER NOT NULL,
    PRIMARY KEY (baseline_id, metric)
);

-- 7. 5초마다 판정 결과 (진단 세션)
CREATE TABLE IF NOT EXISTS window_results (
    session_id    INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    ts            INTEGER NOT NULL,
    stats_json    TEXT    NOT NULL,
    status_json   TEXT    NOT NULL,             -- 비교표
    raw_verdict   TEXT    NOT NULL,
    verdict       TEXT    NOT NULL,
    confidence    TEXT,
    detail_json   TEXT,                         -- 원판정 상세 (busy, weak_signal 등). 허용 판정 '정상+weak_signal' 평가용
    PRIMARY KEY (session_id, ts)
) WITHOUT ROWID;

-- 8. 이벤트: 판정 변경 / 불편해요 / 네트워크 변경 + LLM 설명
CREATE TABLE IF NOT EXISTS events (
    id             INTEGER PRIMARY KEY,
    session_id     INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    ts             INTEGER NOT NULL,
    type           TEXT    NOT NULL CHECK (type IN ('verdict_change','user_mark','network_change','clock_jump')),
    from_verdict   TEXT,
    to_verdict     TEXT,
    confidence     TEXT,
    snapshot_json  TEXT,                        -- 그 순간의 비교표
    llm_model      TEXT,
    prompt_version TEXT,
    llm_request    TEXT,
    llm_response   TEXT,
    llm_latency_ms INTEGER,
    llm_ok         INTEGER,
    fallback_used  INTEGER,
    llm_error      TEXT,                        -- LLM 실패 이유 (기본 문구를 쓴 이유)
    note           TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id, ts);

-- 9. 실험 정답 라벨 (ground truth): 일부러 만든 상황 구간과 기대 판정
CREATE TABLE IF NOT EXISTS ground_truth (
    id            INTEGER PRIMARY KEY,
    session_id    INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    start_ts      INTEGER NOT NULL,
    end_ts        INTEGER NOT NULL,
    scenario      TEXT    NOT NULL,
    expected      TEXT    NOT NULL,
    note          TEXT,
    repro         TEXT,                         -- 상황 재현 여부: 재현됨 | 재현 실패 | 확인 안 함 | 측정값 부족 (NULL = 확인 전)
    repro_note    TEXT,                         -- 재현 판단 근거 (측정값)
    accept_json   TEXT,                         -- 허용 판정 목록 ["신호 약함", "정상+weak_signal"] (NULL = expected 하나)
    repro_check   TEXT                          -- 재현 확인 종류 weak_signal|own_traffic|other_traffic|none (NULL = 기대 판정으로)
);

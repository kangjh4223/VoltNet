"""SQLite 저장소.

- WAL 모드: 측정 스레드가 쓰는 동안에도 읽을 수 있다.
- 연결 하나 + 잠금(lock) 하나로 모든 접근을 직렬화한다 (데이터 양이 작아서 충분).
- 시간은 파이썬에서는 초(float), DB에서는 밀리초(int).
"""
import json
import os
import sqlite3
import threading
import time

from netdiag.models import PingResult, SlowSample, TrafficSample

SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "schema.sql")
DEFAULT_EXT_TARGET = "8.8.8.8"      # schema.sql 의 ext_target 기본값과 같게


def ms(ts):
    return int(round(ts * 1000)) if ts is not None else None


def sec(v):
    return v / 1000.0 if v is not None else None


def _b(v):
    return None if v is None else int(bool(v))


class Storage:
    def __init__(self, path):
        self.path = path                     # 실험 기능(예비 자동 전환)이 진단 판정을 읽기 전용으로 열 때 (11-22)
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.conn.execute("PRAGMA journal_mode = WAL")
            self.conn.execute("PRAGMA foreign_keys = ON")
            with open(SCHEMA_PATH, encoding="utf-8") as f:
                self.conn.executescript(f.read())
            self._migrate()

    # 스키마에 칸을 추가하면 여기에도 적는다. 이미 만들어진 DB 는 CREATE TABLE IF NOT EXISTS 로 바뀌지 않으므로.
    MIGRATIONS = [
        ("baselines", "ext_target", "TEXT NOT NULL DEFAULT '8.8.8.8'"),
        ("sessions", "ext_target", "TEXT DEFAULT '8.8.8.8'"),
        ("ground_truth", "repro", "TEXT"),
        ("ground_truth", "repro_note", "TEXT"),
        ("ground_truth", "accept_json", "TEXT"),
        ("ground_truth", "repro_check", "TEXT"),
        ("window_results", "detail_json", "TEXT"),
        ("events", "llm_error", "TEXT"),
        ("baselines", "hidden", "INTEGER NOT NULL DEFAULT 0"),
        ("baselines", "favorite", "INTEGER NOT NULL DEFAULT 0"),
        # config-v5: 통신사 구간
        ("baselines", "isp_target", "TEXT"),
        ("baselines", "isp_kind", "TEXT"),
        ("baselines", "isp_ping_ok", "INTEGER NOT NULL DEFAULT 1"),
        ("sessions", "isp_target", "TEXT"),
        ("sessions", "isp_kind", "TEXT"),
        ("sessions", "isp_ping_ok", "INTEGER"),
        ("slow_samples", "isp_dns_ms", "REAL"),
        ("slow_samples", "isp_dns_ok", "INTEGER"),
        ("sessions", "peer_targets", "TEXT"),
    ]

    def _migrate(self):
        for table, col, decl in self.MIGRATIONS:
            cols = {r["name"] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            if col not in cols:
                with self.conn:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")

    def _q(self, sql, args=(), many=False):
        with self.lock, self.conn:
            cur = self.conn.executemany(sql, args) if many else self.conn.execute(sql, args)
            return cur

    def _all(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def _one(self, sql, args=()):
        rows = self._all(sql, args)
        return rows[0] if rows else None

    # ---------- 기준 ----------
    def get_baseline(self, name):
        return self._one("SELECT * FROM baselines WHERE name = ?", (name,))

    def get_baseline_by_id(self, bid):
        return self._one("SELECT * FROM baselines WHERE id = ?", (bid,))

    def list_baselines(self, visible_only=False):
        """visible_only=True: 사용자가 목록에서 지운(숨긴) 기준은 빼고 (화면 목록·드롭다운·자동 선택용).
        재생·보고·재계산 같은 도구는 숨긴 기준도 그대로 쓴다 (그 기준과 비교한 진단 세션을 재현해야 하므로)."""
        return self._all(f"""
            SELECT b.*, s.started_at AS measured_at
            FROM baselines b
            LEFT JOIN sessions s ON s.baseline_id = b.id AND s.kind = 'baseline' AND s.status = 'completed'
            {"WHERE b.hidden = 0" if visible_only else ""}
            ORDER BY b.updated_at DESC""")

    def set_baseline_favorite(self, baseline_id, favorite=True):
        """즐겨찾기 표시. 보이는 순서에만 쓰고, 진단 기준 자동 선택에는 쓰지 않는다 (설계 결정 2 그대로)."""
        self._q("UPDATE baselines SET favorite=? WHERE id=?", (_b(favorite), baseline_id))

    def set_baseline_hidden(self, baseline_id, hidden=True):
        """기준을 목록에서 숨기거나(지우기) 다시 보이게 한다. 행·측정값·통계는 지우지 않는다.
        진짜로 지우면 그 기준과 비교한 진단 세션의 baseline_id 가 NULL 이 되어 개인 기준 재생을 못 하기 때문."""
        self._q("UPDATE baselines SET hidden=? WHERE id=?", (_b(hidden), baseline_id))

    def experiment_sessions(self, baseline_id):
        """이 기준과 비교한 실험 세션 id (정답 라벨이 있거나 experiment 메모가 있는 진단 세션).
        이런 기준은 같은 이름 재측정으로 교체하지 않는다 (교체하면 이전 측정이 지워져 실험을 재현할 수 없음)."""
        rows = self._all("""SELECT s.id FROM sessions s WHERE s.kind='diagnosis' AND s.baseline_id=?
                            AND (EXISTS (SELECT 1 FROM ground_truth g WHERE g.session_id = s.id)
                                 OR s.note LIKE '%실험: %') ORDER BY s.id""", (baseline_id,))
        return [r["id"] for r in rows]

    def get_baseline_stats(self, baseline_id):
        rows = self._all("SELECT * FROM baseline_stats WHERE baseline_id = ?", (baseline_id,))
        return {r["metric"]: {k: r[k] for k in ("n", "median", "p10", "p90", "max")} for r in rows}

    def save_baseline(self, name, place, slot, day, ssid, session_id, stats, availability):
        """새 기준 측정이 성공했을 때 호출. 같은 이름의 이전 측정 세션은 삭제한다.
        외부 ping 대상(ext_target)은 기준 측정 세션에 기록된 값을 그대로 쓴다."""
        now = ms(time.time())
        with self.lock, self.conn:
            c = self.conn
            srow = c.execute("SELECT ext_target, isp_target, isp_kind FROM sessions WHERE id = ?",
                             (session_id,)).fetchone()
            ext_target = (srow["ext_target"] if srow else None) or DEFAULT_EXT_TARGET
            isp_target, isp_kind = (srow["isp_target"], srow["isp_kind"]) if srow else (None, None)
            isp_ok = _b(availability.get("isp", True))
            row = c.execute("SELECT id FROM baselines WHERE name = ?", (name,)).fetchone()
            if row:
                bid = row["id"]
                # 시간대·요일·장소도 새 측정 것으로 (자동 선택이 기록된 측정 시간대를 보므로)
                # 숨겼던(목록에서 지운) 기준이면 다시 보이게 한다 (같은 이름으로 새로 측정했으므로)
                c.execute("""UPDATE baselines SET place=?, time_slot=?, day_type=?, ssid=?, gw_ping_ok=?, ext_ping_ok=?,
                             ext_target=?, isp_target=?, isp_kind=?, isp_ping_ok=?, updated_at=?, hidden=0 WHERE id=?""",
                          (place, slot, day, ssid, _b(availability.get("gw", True)), _b(availability.get("ext", True)),
                           ext_target, isp_target, isp_kind, isp_ok, now, bid))
                # 이전 기준 측정 세션 삭제 (ping/slow/traffic은 CASCADE로 같이 삭제됨)
                c.execute("DELETE FROM sessions WHERE baseline_id=? AND kind='baseline' AND id<>?",
                          (bid, session_id))
                c.execute("DELETE FROM baseline_stats WHERE baseline_id=?", (bid,))
            else:
                bid = c.execute("""INSERT INTO baselines(name, place, time_slot, day_type, ssid,
                                   gw_ping_ok, ext_ping_ok, ext_target, isp_target, isp_kind, isp_ping_ok,
                                   created_at, updated_at)
                                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                                (name, place, slot, day, ssid, _b(availability.get("gw", True)),
                                 _b(availability.get("ext", True)), ext_target, isp_target, isp_kind, isp_ok,
                                 now, now)).lastrowid
            c.execute("UPDATE sessions SET baseline_id=? WHERE id=?", (bid, session_id))
            c.executemany("""INSERT INTO baseline_stats(baseline_id, metric, n, median, p10, p90, max, computed_at)
                             VALUES (?,?,?,?,?,?,?,?)""",
                          [(bid, m, v["n"], v["median"], v["p10"], v["p90"], v["max"], now)
                           for m, v in stats.items()])
        return bid

    # ---------- 세션 ----------
    def create_session(self, kind, cfg, baseline_id=None, place=None, net=None, ext_target=None,
                       isp_target=None, isp_kind=None):
        net = net or {}
        return self._q("""INSERT INTO sessions(kind, baseline_id, config_json, started_at, place,
                          ssid, bssid, band, channel, gateway_ip, dns_server, interface, ext_target,
                          isp_target, isp_kind)
                          VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (kind, baseline_id, json.dumps({k: v for k, v in cfg.items() if k != "_knn_model"},
                                                      ensure_ascii=False), ms(time.time()), place,
                        net.get("ssid"), net.get("bssid"), net.get("band"), net.get("channel"),
                        net.get("gateway"), net.get("dns_server"), net.get("interface"),
                        ext_target or DEFAULT_EXT_TARGET, isp_target, isp_kind)).lastrowid

    def set_session_ext_target(self, session_id, ext_target):
        self._q("UPDATE sessions SET ext_target=? WHERE id=?", (ext_target, session_id))

    def set_session_peers(self, session_id, peer_targets):
        """다른 통신사 DNS 목록 'KT=168.126.63.1,…' 을 기록 (측정 시작 뒤 정해지면)."""
        self._q("UPDATE sessions SET peer_targets=? WHERE id=?", (peer_targets, session_id))

    def set_session_isp_target(self, session_id, isp_target, isp_kind):
        """config-v5: 측정을 시작한 뒤 통신사 구간 대상이 정해지면 기록 (기준점 저장 때 이 값을 씀)."""
        self._q("UPDATE sessions SET isp_target=?, isp_kind=? WHERE id=?", (isp_target, isp_kind, session_id))

    def finish_session(self, session_id, status, note=None, availability=None):
        """note 는 기존 메모 뒤에 덧붙인다 (측정 중에 남긴 메모를 지우지 않게)."""
        availability = availability or {}
        self.append_session_note(session_id, note)
        self._q("""UPDATE sessions SET status=?, ended_at=?,
                   gw_ping_ok=COALESCE(?, gw_ping_ok), ext_ping_ok=COALESCE(?, ext_ping_ok),
                   isp_ping_ok=COALESCE(?, isp_ping_ok) WHERE id=?""",
                (status, ms(time.time()), _b(availability.get("gw")),
                 _b(availability.get("ext")), _b(availability.get("isp")), session_id))

    def append_session_note(self, session_id, text):
        if not text:
            return
        self._q("""UPDATE sessions SET note = CASE WHEN note IS NULL OR note = '' THEN ?
                                                   ELSE note || ' / ' || ? END WHERE id=?""",
                (text, text, session_id))

    def get_session(self, session_id):
        return self._one("SELECT * FROM sessions WHERE id=?", (session_id,))

    def list_sessions(self, kind=None):
        if kind:
            return self._all("SELECT * FROM sessions WHERE kind=? ORDER BY id DESC", (kind,))
        return self._all("SELECT * FROM sessions ORDER BY id DESC")

    def abort_stale_sessions(self, now=None, idle_sec=120.0):
        """측정 중에 프로그램이 꺼져서 'running' 으로 남은 세션을 'aborted' 로 정리한다 (시작할 때 부름).

        마지막 측정값(없으면 시작 시각)이 idle_sec 보다 오래된 세션만 정리한다. 측정 중인 세션은 5초마다
        저장하므로, 다른 창에서 지금 측정 중인 세션을 건드리지 않는다. 측정값·정답 라벨은 지우지 않는다.
        끝난 시각은 마지막 측정 시각으로 둔다. 정리한 세션 목록 [(id, kind, 마지막 측정 시각 초)] 을 돌려준다.
        """
        now = time.time() if now is None else now
        rows = self._all("""SELECT s.id, s.kind, s.started_at, MAX(
                                   COALESCE((SELECT MAX(ts) FROM ping_results WHERE session_id = s.id), 0),
                                   COALESCE((SELECT MAX(ts) FROM slow_samples WHERE session_id = s.id), 0),
                                   COALESCE((SELECT MAX(ts) FROM traffic_samples WHERE session_id = s.id), 0)) AS last
                            FROM sessions s WHERE s.status = 'running'""")
        done = []
        for r in rows:
            r["last"] = r["last"] or r["started_at"]
            last = sec(r["last"])
            if now - last < idle_sec:
                continue
            note = (f"비정상 종료: 측정 중에 프로그램이 꺼짐 (마지막 측정 "
                    f"{time.strftime('%m/%d %H:%M:%S', time.localtime(last))}). 다음 실행 때 정리")
            self.append_session_note(r["id"], note)
            self._q("UPDATE sessions SET status='aborted', ended_at=? WHERE id=? AND status='running'",
                    (r["last"], r["id"]))
            done.append((r["id"], r["kind"], last))
        return done

    # ---------- 측정값 ----------
    def insert_items(self, session_id, items):
        pings, isp_pings, peer_pings, slows, traffic = [], [], [], [], []
        for x in items:
            if isinstance(x, PingResult):
                if x.target.startswith("peer:"):
                    peer_pings.append((session_id, x.target[5:], x.seq, ms(x.ts), x.rtt_ms))
                elif x.target == "isp":
                    isp_pings.append((session_id, x.seq, ms(x.ts), x.rtt_ms))
                else:
                    pings.append((session_id, x.target, x.seq, ms(x.ts), x.rtt_ms))
            elif isinstance(x, SlowSample):
                slows.append((session_id, ms(x.ts), _b(x.connected), x.ssid, x.bssid, x.channel, x.band,
                              x.rssi_dbm, x.signal_pct, x.rssi_source, x.rx_rate_mbps, x.tx_rate_mbps,
                              x.dns_ms, _b(x.dns_ok), x.tcp_ms, _b(x.tcp_ok), x.isp_dns_ms, _b(x.isp_dns_ok)))
            elif isinstance(x, TrafficSample):
                traffic.append((session_id, ms(x.ts), x.rx_kbps, x.tx_kbps))
        with self.lock, self.conn:
            c = self.conn
            if pings:
                c.executemany("INSERT OR IGNORE INTO ping_results VALUES (?,?,?,?,?)", pings)
            if isp_pings:
                c.executemany("INSERT OR IGNORE INTO isp_ping_results VALUES (?,?,?,?)", isp_pings)
            if peer_pings:
                c.executemany("INSERT OR IGNORE INTO peer_ping_results VALUES (?,?,?,?,?)", peer_pings)
            if slows:       # 칸 이름을 적어서 넣음 (칸을 ALTER 로 더한 예전 DB 는 칸 순서가 다를 수 있음)
                c.executemany("""INSERT OR IGNORE INTO slow_samples(session_id, ts, connected, ssid, bssid, channel, band,
                                 rssi_dbm, signal_pct, rssi_source, rx_rate_mbps, tx_rate_mbps, dns_ms, dns_ok,
                                 tcp_ms, tcp_ok, isp_dns_ms, isp_dns_ok)
                                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", slows)
            if traffic:
                c.executemany("INSERT OR IGNORE INTO traffic_samples VALUES (?,?,?,?)", traffic)

    def load_items(self, session_id):
        """세션의 측정값 전부를 모델 객체로 (재생, 기준 계산용)."""
        out = []
        for r in self._all("SELECT * FROM ping_results WHERE session_id=?", (session_id,)):
            out.append(PingResult(r["target"], r["seq"], sec(r["ts"]), r["rtt_ms"]))
        for r in self._all("SELECT * FROM isp_ping_results WHERE session_id=?", (session_id,)):
            out.append(PingResult("isp", r["seq"], sec(r["ts"]), r["rtt_ms"]))
        for r in self._all("SELECT * FROM peer_ping_results WHERE session_id=?", (session_id,)):
            out.append(PingResult("peer:" + r["peer"], r["seq"], sec(r["ts"]), r["rtt_ms"]))
        for r in self._all("SELECT * FROM slow_samples WHERE session_id=?", (session_id,)):
            out.append(SlowSample(
                ts=sec(r["ts"]), connected=None if r["connected"] is None else bool(r["connected"]),
                ssid=r["ssid"], bssid=r["bssid"], channel=r["channel"], band=r["band"],
                rssi_dbm=r["rssi_dbm"], signal_pct=r["signal_pct"], rssi_source=r["rssi_source"],
                rx_rate_mbps=r["rx_rate_mbps"], tx_rate_mbps=r["tx_rate_mbps"],
                dns_ms=r["dns_ms"], dns_ok=None if r["dns_ok"] is None else bool(r["dns_ok"]),
                tcp_ms=r["tcp_ms"], tcp_ok=None if r["tcp_ok"] is None else bool(r["tcp_ok"]),
                isp_dns_ms=r.get("isp_dns_ms"),
                isp_dns_ok=None if r.get("isp_dns_ok") is None else bool(r["isp_dns_ok"])))
        for r in self._all("SELECT * FROM traffic_samples WHERE session_id=?", (session_id,)):
            out.append(TrafficSample(sec(r["ts"]), r["rx_kbps"], r["tx_kbps"]))
        out.sort(key=lambda x: x.ts)
        return out

    # ---------- 판정 결과, 이벤트 ----------
    def insert_window_result(self, session_id, res):
        self._q("""INSERT OR REPLACE INTO window_results(session_id, ts, stats_json, status_json, raw_verdict,
                   verdict, confidence, detail_json) VALUES (?,?,?,?,?,?,?,?)""",
                (session_id, ms(res.ts), json.dumps(res.stats, ensure_ascii=False),
                 json.dumps(res.status, ensure_ascii=False), res.raw.label, res.verdict, res.confidence,
                 json.dumps(res.raw.detail or {}, ensure_ascii=False)))

    def insert_event(self, session_id, ts, type_, from_verdict=None, to_verdict=None,
                     confidence=None, snapshot=None, note=None):
        return self._q("""INSERT INTO events(session_id, ts, type, from_verdict, to_verdict, confidence,
                          snapshot_json, note) VALUES (?,?,?,?,?,?,?,?)""",
                       (session_id, ms(ts), type_, from_verdict, to_verdict, confidence,
                        json.dumps(snapshot, ensure_ascii=False) if snapshot is not None else None,
                        note)).lastrowid

    def update_event_llm(self, event_id, model, prompt_version, request, response, latency_ms, ok, fallback,
                         error=None):
        """error: LLM 실패 이유 (기본 문구를 쓴 이유). 성공이면 None."""
        self._q("""UPDATE events SET llm_model=?, prompt_version=?, llm_request=?, llm_response=?,
                   llm_latency_ms=?, llm_ok=?, fallback_used=?, llm_error=? WHERE id=?""",
                (model, prompt_version, json.dumps(request, ensure_ascii=False), response,
                 latency_ms, _b(ok), _b(fallback), error, event_id))

    def list_events(self, session_id):
        return self._all("SELECT * FROM events WHERE session_id=? ORDER BY ts", (session_id,))

    # ---------- 실험 라벨 ----------
    def add_label(self, session_id, start_ts, end_ts, scenario, expected, note=None, accept=None, repro_check=None):
        """accept: 허용 판정 목록 (없으면 expected 하나만 정답). repro_check: 재현 확인 종류 (없으면 기대 판정으로)."""
        return self._q("""INSERT INTO ground_truth(session_id, start_ts, end_ts, scenario, expected, note, accept_json,
                          repro_check) VALUES (?,?,?,?,?,?,?,?)""",
                       (session_id, ms(start_ts), ms(end_ts), scenario, expected, note,
                        json.dumps(list(accept), ensure_ascii=False) if accept else None, repro_check)).lastrowid

    @staticmethod
    def _label_row(r):
        r["start_ts"], r["end_ts"] = sec(r["start_ts"]), sec(r["end_ts"])
        r["accept"] = json.loads(r["accept_json"]) if r.get("accept_json") else None
        return r

    def get_labels(self, session_id):
        rows = self._all("SELECT * FROM ground_truth WHERE session_id=? ORDER BY start_ts", (session_id,))
        return [self._label_row(r) for r in rows]

    def set_label_repro(self, label_id, repro, repro_note=None):
        self._q("UPDATE ground_truth SET repro=?, repro_note=? WHERE id=?", (repro, repro_note, label_id))

    def get_label(self, label_id):
        r = self._one("SELECT * FROM ground_truth WHERE id=?", (label_id,))
        return self._label_row(r) if r else None

    def update_label(self, label_id, expected=None, note=None, accept=None):
        """정답 라벨 고치기 (예: 1차 실험 뒤 정답 정의 보완). note 는 기존 메모 뒤에 덧붙인다."""
        if expected:
            self._q("UPDATE ground_truth SET expected=? WHERE id=?", (expected, label_id))
        if accept is not None:
            self._q("UPDATE ground_truth SET accept_json=? WHERE id=?",
                    (json.dumps(list(accept), ensure_ascii=False) if accept else None, label_id))
        if note:
            self._q("""UPDATE ground_truth SET note = CASE WHEN note IS NULL OR note = '' THEN ?
                                                          ELSE note || ' / ' || ? END WHERE id=?""",
                    (note, note, label_id))

    def replace_baseline_stats(self, baseline_id, stats, availability):
        """같은 측정 세션으로 기준 통계만 다시 계산했을 때 (recompute-baselines). 측정 세션은 그대로."""
        now = ms(time.time())
        with self.lock, self.conn:
            c = self.conn
            c.execute("DELETE FROM baseline_stats WHERE baseline_id=?", (baseline_id,))
            c.executemany("""INSERT INTO baseline_stats(baseline_id, metric, n, median, p10, p90, max, computed_at)
                             VALUES (?,?,?,?,?,?,?,?)""",
                          [(baseline_id, m, v["n"], v["median"], v["p10"], v["p90"], v["max"], now)
                           for m, v in stats.items()])
            c.execute("UPDATE baselines SET gw_ping_ok=?, ext_ping_ok=?, updated_at=? WHERE id=?",
                      (_b(availability.get("gw", True)), _b(availability.get("ext", True)), now, baseline_id))

    def baseline_session(self, baseline_id):
        """기준을 만든 측정 세션 (가장 최근 completed)."""
        return self._one("""SELECT * FROM sessions WHERE baseline_id=? AND kind='baseline' AND status='completed'
                            ORDER BY started_at DESC LIMIT 1""", (baseline_id,))

    def get_window_verdicts(self, session_id):
        """실시간 진단 때 저장된 5초 판정 [(ts 초, 확정 판정, 원판정, 원판정 상세 또는 None)].
        상세는 detail_json 칸이 생기기 전 세션이면 None."""
        rows = self._all("""SELECT ts, verdict, raw_verdict, detail_json FROM window_results WHERE session_id=?
                            ORDER BY ts""", (session_id,))
        return [(sec(r["ts"]), r["verdict"], r["raw_verdict"],
                 json.loads(r["detail_json"]) if r["detail_json"] else None) for r in rows]

    def live_accuracy(self, session_id):
        """실시간 진단 때 저장된 판정(window_results)과 정답 라벨 비교."""
        return self._all("""
            SELECT g.scenario, g.expected, COUNT(*) AS windows,
                   SUM(CASE WHEN w.verdict = g.expected THEN 1 ELSE 0 END) AS correct
            FROM ground_truth g
            JOIN window_results w ON w.session_id = g.session_id AND w.ts BETWEEN g.start_ts AND g.end_ts
            WHERE g.session_id = ? AND w.verdict <> '판정 중'
            GROUP BY g.id ORDER BY g.start_ts""", (session_id,))

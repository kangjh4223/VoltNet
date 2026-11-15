import os
import sqlite3
import time

from netdiag.config import load_config
from netdiag.probes.sim import generate
from netdiag.storage.db import Storage
from netdiag.tools.backup import backup_db


def test_backup_copies_wal_contents_and_never_overwrites(tmp_path):
    src = str(tmp_path / "src.db")
    st = Storage(src)                                   # 연결을 열어 둔 채(WAL 에 남은 내용 포함) 백업
    sid = st.create_session("diagnosis", load_config(), place="집")
    items, _ = generate([("normal", 20)], time.time() - 30, seed=1)
    st.insert_items(sid, items)
    now = time.mktime((2026, 11, 15, 9, 30, 0, 0, 0, -1))
    d1, info = backup_db(src, str(tmp_path / "usb"), now=now)
    d2, _ = backup_db(src, str(tmp_path / "usb"), now=now)
    assert os.path.basename(d1) == "netdiag_20261115_093000.db"
    assert os.path.basename(d2) == "netdiag_20261115_093000_2.db"
    assert info["integrity"] == "ok" and info["sessions"] == 1 and info["ping_results"] == 40
    c = sqlite3.connect(d1)
    assert c.execute("SELECT place FROM sessions").fetchone()[0] == "집"
    c.close()


def test_backup_missing_source(tmp_path):
    import pytest
    with pytest.raises(FileNotFoundError):
        backup_db(str(tmp_path / "none.db"), str(tmp_path / "out"))

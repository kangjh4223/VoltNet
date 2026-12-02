"""Wi-Fi 연결 정보 입력 (실험 기능, 11-23): 순수 함수 + 확인 전 프로필 정리."""
from netdiag.experimental import added, creds


def test_password_rules():
    assert creds.password_problem("") and "8자" in creds.password_problem("1234567")
    assert creds.password_problem("z" * 64) and creds.password_problem("12345678") is None
    assert creds.password_problem("ab" * 32) is None                     # 16진수 64자리 키
    assert "영문" in creds.password_problem("비밀번호12345")
    assert creds.password_kind("rsna_psk") == "psk" and creds.password_kind("wpa3_sae") == "psk"
    assert creds.password_kind("wpa3_ent") == "enterprise" and creds.password_kind("open") == "open"


def test_profile_xml():
    x = creds.psk_profile_xml("A&B <5G>", "rsna_psk", "p<a>ss&word")
    assert "<name>A&amp;B &lt;5G&gt;</name>" in x and "<keyMaterial>p&lt;a&gt;ss&amp;word</keyMaterial>" in x
    assert "<authentication>WPA2PSK</authentication>" in x and "<connectionMode>manual</connectionMode>" in x
    assert "passPhrase" in x and "transitionMode" not in x
    w = creds.psk_profile_xml("x", "wpa3_sae", "12345678")
    assert "WPA3SAE" in w and "transitionMode" in w


def test_band_base_and_siblings():
    for a, b in (("012345_5G", "012345"), ("iptime5G", "iptime"), ("KT_GiGA_5G_Wave2", "KT_GiGA_Wave2"),
                 ("KT_GiGA_2G_Wave2", "KT_GiGA_Wave2"), ("Cafe 5GHz", "Cafe"), ("My_5G-2", "My"), ("5G", "5G"),
                 ("plain", "plain")):
        assert creds.band_base(a) == b, a
    rows = [
        {"ssid": "012345", "profile": "012345", "auth": "rsna_psk", "best": {"bssid": "04:09:a5:0b:be:85"}},
        {"ssid": "012345_5G", "profile": None, "auth": "rsna_psk", "best": {"bssid": "42:09:a5:0b:be:86"}},
        {"ssid": "Other_5G", "profile": None, "auth": "rsna_psk", "best": {"bssid": "00:00:00:00:00:01"}},
        {"ssid": "School_5G", "profile": None, "auth": "wpa3_ent", "best": {}},
        {"ssid": "School", "profile": "School", "auth": "wpa3_ent", "best": {}},
    ]
    assert creds.siblings(rows) == {"012345_5G": "012345"}


def test_retarget_profile_xml():
    src = ('<?xml version="1.0"?><WLANProfile xmlns="x"><name>012345</name><SSIDConfig><SSID><hex>3031</hex>'
           '<name>012345</name></SSID></SSIDConfig><connectionType>ESS</connectionType><connectionMode>auto'
           '</connectionMode><MSM><security><authEncryption><authentication>WPA2PSK</authentication>'
           '<useOneX>false</useOneX></authEncryption><sharedKey><keyType>passPhrase</keyType><protected>true'
           '</protected><keyMaterial>01000000D08C</keyMaterial></sharedKey></security></MSM></WLANProfile>')
    out = creds.retarget_profile_xml(src, "012345_5G")
    assert out.count("012345_5G") == 2 and "<hex>" not in out and "<connectionMode>manual</connectionMode>" in out
    assert "<keyMaterial>01000000D08C</keyMaterial>" in out
    assert creds.retarget_profile_xml(src.replace("<useOneX>false", "<useOneX>true"), "y") is None


def test_short_fail():
    assert creds.short_fail("측정 어댑터가 이 보안 방식(WPA3-Personal)을 지원하지 않아요") == "외장 어댑터 미지원 (WPA3-Personal)"
    assert creds.short_fail("저장된 정보: 로그인하는 Wi-Fi(Enterprise)라 ...") == "로그인 Wi-Fi · 외장으로 한 번 로그인 필요"
    assert creds.short_fail("시간 초과") == "연결 실패 (시간 초과)"


def test_added_registry(tmp_path):
    p = str(tmp_path / "a.json")
    assert added.load(p) == []
    added.add("Net", "Net", "{ABC}", "password", p)
    added.add("Net_5G", "Net_5G", "abc", "sibling:Net", p)
    assert added.get("Net", p)["guid"] == "abc" and len(added.load(p)) == 2
    added.drop("Net", p)
    assert [x["ssid"] for x in added.load(p)] == ["Net_5G"]


def test_settle_added(monkeypatch, tmp_path):
    """측정 뒤: 붙었으면 확인, 비밀번호 탓으로 못 붙었으면 지움, 어댑터 탓이면 그대로, 재지 않은 다른 대역용은 지움."""
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.service import WifiService
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    deleted = []
    monkeypatch.setattr(pl, "delete_profile", lambda iface, name: deleted.append(name))
    for s, src in (("ok", "password"), ("bad", "password"), ("sib", "sibling:home"), ("hw", "password"),
                   ("unmeasured", "sibling:home")):
        added.add(s, s, "g", src)
    results = [{"ssid": "ok", "connect_ok": True}, {"ssid": "bad", "connect_ok": False, "note": "시간 초과"},
               {"ssid": "sib", "connect_ok": False, "note": "시간 초과"},
               {"ssid": "hw", "connect_ok": False, "note": "측정 어댑터가 이 보안 방식(WPA3-Personal)을 지원하지 않아요"}]
    WifiService()._settle_added("Wi-Fi", results, shared=["sib", "unmeasured"])
    assert sorted(deleted) == ["bad", "sib", "unmeasured"]
    assert [x["ssid"] for x in added.load()] == ["hw"]
    assert results[1]["password_removed"] and "다시 입력" in results[1]["note"]
    assert "'home' 와 같은 비밀번호로는" in results[2]["note"]


def test_retarget_to_other_auth():
    src = creds.psk_profile_xml("Home", "rsna_psk", "12345678").replace("<protected>false", "<protected>true")
    w = creds.retarget_profile_xml(src, "Cafe", "wpa3_sae")
    assert "<name>Cafe</name>" in w and "WPA3SAE" in w and w.count("transitionMode") == 2
    back = creds.retarget_profile_xml(w, "Old", "rsna_psk")
    assert "WPA2PSK" in back and "transitionMode" not in back
    assert creds.has_shared_key(src) and not creds.has_shared_key(src.replace("<useOneX>false", "<useOneX>true"))


def test_login_xml():
    p = creds.peap_profile_xml("School <A>", "wpa3_ent")
    assert "<name>School &lt;A&gt;</name>" in p and "<authentication>WPA3ENT</authentication>" in p
    assert "<useOneX>true</useOneX>" in p and ">true</PerformServerValidation>" in p      # 서버 확인은 켬
    assert "WPA2</authentication>" in creds.peap_profile_xml("x", "rsna")
    u = creds.eap_user_xml("DOM" + chr(92) + "kim", "p<w>")
    assert "<MsChapV2:Username>kim</MsChapV2:Username>" in u and "<MsChapV2:LogonDomain>DOM<" in u
    assert "<MsChapV2:Password>p&lt;w&gt;</MsChapV2:Password>" in u
    assert creds.login_problem("", "x") and creds.login_problem("id", "") and creds.login_problem("id", "x") is None


def test_enterprise_auth_tries():
    """WPA3 기업용이면 WPA2 기업용도 시도 (외장 MediaTek USB 는 WPA3 기업용 미지원, 학교 AP 는 겸용. 12-02)."""
    assert creds.enterprise_auth_tries("wpa3_ent") == ["wpa3_ent", "rsna"]
    assert creds.enterprise_auth_tries("rsna") == ["rsna"]
    assert creds.enterprise_auth_tries("???") == ["rsna"]


def test_added_per_adapter(tmp_path):
    p = str(tmp_path / "a.json")
    added.add("School", "School", "{AAA}", "login", p)
    added.add("School", "School", "{BBB}", "login", p)             # 같은 SSID, 다른 어댑터 -> 둘 다
    added.add("School", "School", "aaa", "login", p)               # 같은 어댑터 다시 -> 하나로
    assert sorted(e["guid"] for e in added.entries("School", p)) == ["aaa", "bbb"]
    added.drop("School", p)
    assert added.entries("School", p) == []


def test_add_login_both_adapters_with_wpa2_fallback(monkeypatch, tmp_path):
    """내장·외장 중 프로필이 없는 쪽마다 만들고, WPA3 기업용을 거절하는 외장에는 WPA2 기업용으로."""
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.service import WifiService
    monkeypatch.setattr(added, "default_path", lambda: str(tmp_path / "added.json"))
    have = {"Wi-Fi": set(), "Wi-Fi 2": set()}
    sets, logins = [], []

    def set_xml(alias, xml, all_users=False):
        assert all_users                         # 아이디·비밀번호 Wi-Fi 는 모든 사용자 프로필 (12-02)
        a = "WPA3ENT" if "<authentication>WPA3ENT<" in xml else "WPA2"
        sets.append((alias, a))
        if alias == "Wi-Fi 2" and a == "WPA3ENT":
            return False, "not supported"
        have[alias].add("School")
        return True, ""
    monkeypatch.setattr(pl, "set_profile_xml", set_xml)
    monkeypatch.setattr(pl, "set_login", lambda alias, name, x: (logins.append(alias), (True, ""))[1])
    monkeypatch.setattr(pl, "profile_names", lambda alias: sorted(have[alias]))
    monkeypatch.setattr(pl, "profile_xml", lambda alias, name: "")
    monkeypatch.setattr(pl, "wifi_state", lambda alias: {"guid": "g-" + alias})
    monkeypatch.setattr(pl, "delete_profile", lambda alias, name: None)
    svc = WifiService.__new__(WifiService)
    monkeypatch.setattr(WifiService, "adapters", lambda self: ("Wi-Fi", "Wi-Fi 2"))
    out = svc.add_login("School", "wpa3_ent", "2024123", "pw")
    assert out["adapters"] == [("Wi-Fi", "wpa3_ent"), ("Wi-Fi 2", "rsna")]
    assert sets == [("Wi-Fi", "WPA3ENT"), ("Wi-Fi 2", "WPA3ENT"), ("Wi-Fi 2", "WPA2")] and logins == ["Wi-Fi", "Wi-Fi 2"]
    assert len(added.entries("School")) == 2

    have["Wi-Fi"] = {"School"}                                       # 내장에는 이미 있고 외장에만 없으면 외장만
    have["Wi-Fi 2"] = set()
    sets.clear()
    out = svc.add_login("School", "wpa3_ent", "2024123", "pw")
    assert out["adapters"] == [("Wi-Fi 2", "rsna")] and all(a == "Wi-Fi 2" for a, _ in sets)


def test_login_row_when_external_lacks_profile():
    """내장에 저장돼 있어도 외장에 없으면 아이디·비밀번호 입력 대상 (외장으로 재려면 필요, 12-02)."""
    from netdiag.ui import scanview
    rows = [{"ssid": "School", "auth": "wpa3_ent", "profile": "School", "connected": True, "eligible": True,
             "best": {}}]
    scan = {"rows": rows, "external": "Wi-Fi 2", "ext_profiles": []}
    assert scanview.table(scan)[0]["login"]
    assert not scanview.table(dict(scan, ext_profiles=["School"]))[0]["login"]
    assert not scanview.table(dict(scan, external=None))[0]["login"]


def test_login_siblings():
    """같은 이름의 다른 대역 (학교 '…_2.4G' → '…', '…_5G'). 이름이 다른 eduroam·비밀번호 Wi-Fi 는 빼기."""
    rows = [{"ssid": "Campus_2.4G", "auth": "wpa3_ent"}, {"ssid": "Campus", "auth": "wpa3_ent"},
            {"ssid": "Campus_5G", "auth": "wpa3_ent"}, {"ssid": "eduroam", "auth": "rsna"},
            {"ssid": "Campus_Guest", "auth": "rsna_psk"}, {"ssid": "Campus_5G", "auth": "wpa3_ent"}]
    assert creds.login_siblings(rows, ["Campus_2.4G"]) == [("Campus", "wpa3_ent"), ("Campus_5G", "wpa3_ent")]
    assert creds.login_siblings(rows, ["eduroam"]) == []
    assert creds.login_siblings(rows, ["Campus", "Campus_5G"]) == [("Campus_2.4G", "wpa3_ent")]


def test_server_trust_carried_into_new_profile():
    """사용자가 이미 받아들인 학교 루트 인증서를 새 프로필에 (12-02: 없으면 처음 연결 때 Windows 가 물어 뒤에서 연결하면 멈춤)."""
    saved = ('<WLANProfile><MSM><security><authEncryption><useOneX>true</useOneX></authEncryption><OneX><EAPConfig>'
             '<ServerValidation><DisableUserPromptForServerValidation>false</DisableUserPromptForServerValidation>'
             '<ServerNames>radius.example.ac.kr</ServerNames><TrustedRootCA>a4 9e 01 </TrustedRootCA>'
             '<TrustedRootCA>bb cc</TrustedRootCA></ServerValidation></EAPConfig></OneX></security></MSM></WLANProfile>')
    t = creds.server_trust(saved)
    assert t == {"roots": ["a4 9e 01", "bb cc"], "names": "radius.example.ac.kr"}
    assert creds.server_trust(saved.replace("<useOneX>true", "<useOneX>false")) is None      # 비밀번호 Wi-Fi
    assert creds.server_trust(saved.replace("<TrustedRootCA>a4 9e 01 </TrustedRootCA><TrustedRootCA>bb cc</TrustedRootCA>",
                                            "")) is None                                     # 받아들인 인증서 없음
    x = creds.peap_profile_xml("School", "rsna", t)
    assert ("<ServerNames>radius.example.ac.kr</ServerNames><TrustedRootCA>a4 9e 01</TrustedRootCA>"
            "<TrustedRootCA>bb cc</TrustedRootCA></ServerValidation>") in x
    assert "<PerformServerValidation" in x and ">true</PerformServerValidation>" in x       # 확인은 그대로 켬
    assert "<ServerNames></ServerNames></ServerValidation>" in creds.peap_profile_xml("School", "rsna")


def test_add_login_uses_trust_from_sibling(monkeypatch, tmp_path):
    """외장에 새로 만들 때 내장의 같은 이름(없으면 다른 대역) 프로필의 받아들인 인증서를 씀."""
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.service import WifiService
    monkeypatch.setattr(added, "default_path", lambda: str(tmp_path / "added.json"))
    sib = ('<WLANProfile><name>School_2.4G</name><SSIDConfig><SSID><name>School_2.4G</name></SSID></SSIDConfig>'
           '<connectionMode>auto</connectionMode><MSM><security><authEncryption><authentication>WPA3ENT</authentication>'
           '<encryption>AES</encryption><useOneX>true</useOneX></authEncryption><ServerValidation><ServerNames></ServerNames>'
           '<TrustedRootCA>11 22</TrustedRootCA></ServerValidation><AcceptServerName>true</AcceptServerName>'
           '</security></MSM></WLANProfile>')
    have = {"Wi-Fi": {"School_2.4G": sib, "Home": "<useOneX>false</useOneX>"}, "Wi-Fi 2": {}}
    made = []
    monkeypatch.setattr(pl, "profile_names", lambda alias: sorted(have[alias]))
    monkeypatch.setattr(pl, "profile_xml", lambda alias, name: have[alias][name])
    monkeypatch.setattr(pl, "set_profile_xml", lambda alias, xml, all_users=False: (made.append((alias, xml)), (True, ""))[1])
    monkeypatch.setattr(pl, "set_login", lambda *a: (True, ""))
    monkeypatch.setattr(pl, "wifi_state", lambda alias: {"guid": "g-" + alias})
    monkeypatch.setattr(WifiService, "adapters", lambda self: ("Wi-Fi", "Wi-Fi 2"))
    WifiService.__new__(WifiService).add_login("School", "rsna", "id", "pw")
    assert made and all("<TrustedRootCA>11 22</TrustedRootCA>" in x and "<AcceptServerName>true" in x
                        and "<name>School</name>" in x and "School_2.4G" not in x
                        and "<connectionMode>manual</connectionMode>" in x and "<authentication>WPA2</authentication>" in x
                        for _a, x in made)

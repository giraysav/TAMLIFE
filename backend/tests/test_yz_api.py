# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""TAM analiz ajani: arka plan isleri, HTTP uclari ve MCP sunucusu (2026-11-29). Gercek model cagrilmaz; ajan sahte modelle calisir."""

from __future__ import annotations

import json
import threading
import time
import urllib.error

import pytest
from conftest import giris, kullanici_ekle, musteri_ekle
from test_yz import Senaryo, _arac, _son, _veri

from app import dil
from app.db import oturum
from app.models import YzAnaliz
from app.session import Principal
from app.yz import ajan, araclar, hizli, isler, mcp, saglayici, yerel_sunucu

TAM_A = Principal(username="tam_a", role="TeamMember", is_admin=False)


@pytest.fixture()
def hazir_ortam(monkeypatch):
    """Model ayarli ortam, analiz modu AJAN (model araclari kendisi cagirir). Gercek uygulama baslatilmaz."""
    for ad, deger in (("TAMLIFE_YZ_YEREL_ADRES", "http://127.0.0.1:8088"), ("TAMLIFE_YZ_YEREL_MODEL", "qwen3.5-4b"), ("TAMLIFE_YZ_YEREL_ANAHTAR", "gizli-123"), ("TAMLIFE_YZ_AJAN_MODU", "ajan")):
        monkeypatch.setenv(ad, deger)
    monkeypatch.setattr(yerel_sunucu, "hazirla", lambda *a, **k: None)
    monkeypatch.setattr(yerel_sunucu, "saglikli", lambda *a, **k: False)  # /yz/durum yonetilmeyen uygulama icin ag yoklar: canli sunucudaki 8088'e gercek istek gitmesin
    isler.sifirla()
    yield monkeypatch
    isler.sifirla()


@pytest.fixture()
def hizli_ortam(monkeypatch):
    """Model ayarli ortam, analiz modu HIZLI (varsayilan): kural tabanli rapor + kisa model yorumu. Uygulama baslatma / durdurma sahte."""
    for ad, deger in (("TAMLIFE_YZ_YEREL_ADRES", "http://127.0.0.1:8088"), ("TAMLIFE_YZ_YEREL_MODEL", "qwen3.5-2b"), ("TAMLIFE_YZ_YEREL_ANAHTAR", "gizli-123")):
        monkeypatch.setenv(ad, deger)
    monkeypatch.delenv("TAMLIFE_YZ_AJAN_MODU", raising=False)
    monkeypatch.delenv("TAMLIFE_YZ_YORUM", raising=False)  # varsayilan: istege bagli (her istekte yorum: True verilir)
    monkeypatch.setattr(yerel_sunucu, "hazirla", lambda *a, **k: None)
    monkeypatch.setattr(yerel_sunucu, "durdur", lambda **k: False)
    monkeypatch.setattr(yerel_sunucu, "saglikli", lambda *a, **k: False)  # bkz. hazir_ortam
    isler.sifirla()
    hizli.onbellegi_temizle()
    yield monkeypatch
    isler.sifirla()
    hizli.onbellegi_temizle()


def _bekle(is_id, user, sn=40.0):
    son = time.monotonic() + sn
    while time.monotonic() < son:
        d = isler.oku(is_id, user)
        if d["durum"] != "calisiyor":
            assert d["kayit_id"]  # biten is kaydi yazilmadan 'bitti' gorunmez (yaris duzeltmesi)
            return d
        time.sleep(0.05)
    raise AssertionError("is bitmedi")


def _sahte_ajan(monkeypatch, sen):
    """isler._kos'un cagirdigi ajan.calistir'i sahte modelle sarar (ayarlar, yetki ve gecmis kaydi gercek)."""
    gercek = ajan.calistir
    monkeypatch.setattr(isler.ajan, "calistir", lambda db, user, soru, musteri_id=None, **k: gercek(db, user, soru, musteri_id, mesaj=sen, **k))


def test_api_ajan_modunda_hazir_degilken_503_ve_durum_eksikleri_listeler(istemci, monkeypatch):
    for ad in ("TAMLIFE_YZ_YEREL_ADRES", "TAMLIFE_YZ_YEREL_MODEL", "TAMLIFE_YZ_YEREL_ANAHTAR"):
        monkeypatch.delenv(ad, raising=False)
    monkeypatch.setenv("TAMLIFE_YZ_AJAN_MODU", "ajan")
    isler.sifirla()
    kullanici_ekle("yonetici", "admin")
    assert istemci.get("/api/v1/yz/durum").status_code == 401  # oturumsuz
    giris(istemci, "yonetici")
    d = istemci.get("/api/v1/yz/durum").json()["data"]
    assert d["hazir"] is False and "TAMLIFE_YZ_YEREL_ADRES" in d["eksik"] and d["model"] is None and d["ajan_modu"] == "ajan"
    assert d["yonetilen"] is False and d["calisiyor"] is False  # uygulama yolu ayarli degil, calisan yok
    r = istemci.post("/api/v1/yz/analiz", json={"soru": "Portföyün durumu nedir?"})
    assert r.status_code == 503 and "TAMLIFE_YZ_YEREL_ADRES" in r.json()["detail"]
    monkeypatch.setenv("TAMLIFE_YZ_YEREL_ADRES", "http://127.0.0.1:8088")
    monkeypatch.setenv("TAMLIFE_YZ_YEREL_MODEL", "m")
    assert istemci.post("/api/v1/yz/analiz", json={"soru": "kisa"}).status_code == 422  # ajan modunda soru en az 5 karakter
    assert istemci.post("/api/v1/yz/analiz", json={}).status_code == 422


def test_api_analiz_baslat_oku_gecmis_ve_yetki(istemci, hazir_ortam):
    _, _, alfa, beta, _ = _veri()
    _sahte_ajan(hazir_ortam, Senaryo(_arac("musteri_listesi", {}), _son("## Özet\nMusteri-01 öne çıktı.")))
    assert giris(istemci, "tam_a").status_code == 200
    assert istemci.post("/api/v1/yz/analiz", json={"soru": "Beta için analiz yap", "musteri_id": beta}).status_code == 404  # baskasinin karti
    r = istemci.post("/api/v1/yz/analiz", json={"soru": "Portföyümü incele", "musteri_id": alfa})
    assert r.status_code == 200
    is_id = r.json()["data"]["id"]
    d = _bekle(is_id, TAM_A)
    assert d["durum"] == "tamam" and d["yanit"] == "## Özet\nAlfa Holding öne çıktı." and d["iz_sayisi"] == 1 and d["iz"][0]["arac"] == "musteri_listesi"
    canli = istemci.get(f"/api/v1/yz/analiz/{is_id}", params={"ilk": 1}).json()["data"]
    assert canli["iz"] == [] and canli["iz_sayisi"] == 1 and canli["kayit_id"]  # ilk=1: yalniz yeni kayitlar
    gecmis = istemci.get("/api/v1/yz/gecmis").json()["data"]["analizler"]
    assert len(gecmis) == 1 and gecmis[0]["durum"] == "tamam" and gecmis[0]["arac"] == 1
    tek = istemci.get(f"/api/v1/yz/gecmis/{gecmis[0]['id']}").json()["data"]
    assert tek["yanit"].startswith("## Özet") and tek["mod"] == "gercek" and tek["iz"][0]["arac"] == "musteri_listesi"
    with oturum() as db:
        satir = db.get(YzAnaliz, gecmis[0]["id"])
        assert "gizli-123" not in json.dumps([satir.question, satir.answer, satir.trace, satir.usage])  # anahtar hicbir yere yazilmaz
    # baska kullanici bu isi ve gecmisi goremez; admin gorur
    istemci.cookies.clear()
    giris(istemci, "tam_b")
    assert istemci.get(f"/api/v1/yz/analiz/{is_id}").status_code == 404
    assert istemci.get(f"/api/v1/yz/gecmis/{gecmis[0]['id']}").status_code == 404
    assert istemci.get("/api/v1/yz/gecmis").json()["data"]["analizler"] == []
    istemci.cookies.clear()
    giris(istemci, "yonetici")
    assert istemci.get(f"/api/v1/yz/gecmis/{gecmis[0]['id']}").status_code == 200
    assert len(istemci.get("/api/v1/yz/gecmis").json()["data"]["analizler"]) == 1


def test_api_istirak_secilince_cati_baskasininsa_403_is_baslamaz(istemci, hizli_ortam):
    _, b, alfa, _, _ = _veri()
    enerji = musteri_ekle("Alfa Enerji", sahip=b, ust=alfa)  # cati Alfa tam_a'nin; bu istirak tam_b'nin
    assert giris(istemci, "tam_b").status_code == 200
    assert istemci.post("/api/v1/yz/analiz", json={"musteri_id": 99999999999999999999}).status_code == 422  # sinir disi kimlik: 500 degil 422
    assert istemci.post("/api/v1/yz/analiz", json={"musteri_id": 0}).status_code == 422
    r = istemci.post("/api/v1/yz/analiz", json={"musteri_id": enerji})
    assert r.status_code == 403 and "çatı" in r.json()["detail"]
    assert istemci.get("/api/v1/yz/gecmis").json()["data"]["analizler"] == []  # is hic baslamadi
    istemci.cookies.clear()
    giris(istemci, "tam_a")
    r2 = istemci.post("/api/v1/yz/analiz", json={"musteri_id": enerji})  # cati sahibi: aile analizi
    assert r2.status_code == 200 and _bekle(r2.json()["data"]["id"], TAM_A)["durum"] == "tamam"


def test_arka_plan_isi_istegin_dilinde_mesaj_uretir_odak_notu_olmayan_portfoy_analizi_etiketlenir(hazir_ortam):
    """Is parcacigi bos baglamla baslar (ContextVar kopyalanmaz): dil ayri tasinmazsa Ingilizce arayuzde hata mesaji Turkce kalirdi."""
    _veri()
    _sahte_ajan(hazir_ortam, Senaryo(_son("")))  # bos yanit -> 'YZ bos yanit dondurdu' hatasi
    jeton = dil.ayarla("en")
    try:
        is_id = isler.baslat(TAM_A, "Portföyümü incele lütfen", None, "musteri")
    finally:
        dil.geri_al(jeton)
    d = _bekle(is_id, TAM_A)
    assert d["durum"] == "hata" and d["hata"] == "The AI returned an empty answer."
    jeton = dil.ayarla("tr")
    try:
        is_id2 = isler.baslat(TAM_A, "Portföyümü incele lütfen", None, "musteri")
    finally:
        dil.geri_al(jeton)
    assert _bekle(is_id2, TAM_A)["hata"] == "YZ boş yanıt döndürdü."


def test_kullanici_basina_tek_etkin_analiz_ve_iptal(istemci, hazir_ortam):
    _veri()
    serbest = threading.Event()

    def yavas(**k):
        serbest.wait(5)
        return _son("bitti")

    _sahte_ajan(hazir_ortam, yavas)
    giris(istemci, "tam_a")
    is_id = istemci.post("/api/v1/yz/analiz", json={"soru": "Uzun süren analiz"}).json()["data"]["id"]
    assert istemci.post("/api/v1/yz/analiz", json={"soru": "İkinci analiz isteği"}).status_code == 409  # etkin is varken
    assert istemci.delete(f"/api/v1/yz/analiz/{is_id}").json()["data"]["iptal"] is True
    serbest.set()
    d = _bekle(is_id, TAM_A)
    assert d["durum"] in ("iptal", "tamam")  # iptal bayragi arac turunda yakalanir; model donusu sonrasi yanit da gelebilir
    assert istemci.delete(f"/api/v1/yz/analiz/{is_id}").json()["data"]["iptal"] is False  # bitmis is tekrar iptal edilmez
    assert istemci.post("/api/v1/yz/analiz", json={"soru": "Yeni analiz baslatilabilir"}).status_code == 200  # is bitince yeni analiz serbest


def test_panel_doluyken_429(istemci, hazir_ortam, monkeypatch):
    _veri()
    monkeypatch.setattr(isler, "EN_COK_ETKIN", 0)
    giris(istemci, "tam_a")
    assert istemci.post("/api/v1/yz/analiz", json={"soru": "Panel dolu mu?"}).status_code == 429


def test_beklenmeyen_hata_sade_mesaj_anahtar_yok(istemci, hazir_ortam):
    _veri()

    def patla(**k):
        raise RuntimeError("ic hata gizli-123 detayi")

    _sahte_ajan(hazir_ortam, patla)
    giris(istemci, "tam_a")
    is_id = istemci.post("/api/v1/yz/analiz", json={"soru": "Hata verecek analiz"}).json()["data"]["id"]
    d = _bekle(is_id, TAM_A)
    assert d["durum"] == "hata" and "beklenmeyen" in d["hata"] and "gizli-123" not in json.dumps(d) and "ic hata" not in d["hata"]


# --- hizli mod: kural tabanli rapor + kisa model yorumu ---------------------------------------------------------------------------------
TAM_B = Principal(username="tam_b", role="TeamMember", is_admin=False)


def _yorum_cevabi(metin):
    return {"model": "qwen3.5-2b", "choices": [{"finish_reason": "stop", "message": {"content": metin}}], "usage": {"prompt_tokens": 320, "completion_tokens": 90}}


def _bekle_yorum(is_id, user, durum, sn=40.0):
    """Yorum asamasinin istenen duruma gelmesini bekler (is hala 'calisiyor' olabilir)."""
    son = time.monotonic() + sn
    while time.monotonic() < son:
        d = isler.oku(is_id, user)
        if d["yorum_durumu"] == durum:
            return d
        time.sleep(0.05)
    raise AssertionError(f"yorum_durumu {durum} olmadi")


def test_hizli_mod_model_kapaliyken_kural_tabanli_rapor_hazir(istemci, monkeypatch):
    for ad in ("TAMLIFE_YZ_YEREL_ADRES", "TAMLIFE_YZ_YEREL_MODEL", "TAMLIFE_YZ_AJAN_MODU"):
        monkeypatch.delenv(ad, raising=False)
    isler.sifirla()
    _, _, alfa, beta, _ = _veri()
    giris(istemci, "tam_a")
    assert istemci.post("/api/v1/yz/analiz", json={"musteri_id": beta}).status_code == 404  # baskasinin karti
    r = istemci.post("/api/v1/yz/analiz", json={"musteri_id": alfa})  # soru yok: hizli modda gerekmez, model de gerekmez
    assert r.status_code == 200
    d = _bekle(r.json()["data"]["id"], TAM_A)
    assert d["durum"] == "tamam" and d["yorum_durumu"] == "kapali" and d["model"] == ""
    assert "## Özet" in d["yanit"] and "## Bulgular" in d["yanit"] and "## Eksik veri" in d["yanit"]
    assert "Alfa Holding" in d["yanit"] and "Musteri-01" not in d["yanit"]  # model olmasa da kodlar yerelde gercek adla degisir
    assert d["kullanim"]["mod"] == "hizli" and d["kullanim"]["tur"] == 0 and d["iz_sayisi"] >= 8 and all(i["tur"] == "arac" and i["ms"] >= 0 for i in d["iz"])
    assert "Beta" not in d["yanit"]
    gecmis = istemci.get("/api/v1/yz/gecmis").json()["data"]["analizler"]
    assert len(gecmis) == 1 and gecmis[0]["durum"] == "tamam"
    assert gecmis[0]["soru"] == "Alfa Holding analizi"  # odak notu yok: gecmis satiri bos degil, hangi musteri oldugu okunur
    isler.sifirla()
    assert istemci.get("/api/v1/yz/durum").json()["data"]["ajan_modu"] == "hizli"


def test_hizli_mod_yorum_eklenir_sayi_dogrulanir_onbellek_ve_veri_gizliligi(istemci, hizli_ortam):
    _, _, alfa, _, _ = _veri()
    giden: list[str] = []

    def sahte(url, basliklar, govde, zaman_asimi):
        giden.append(govde.decode("utf-8"))
        return _yorum_cevabi("Musteri-01 için en kritik risk açık alarmlardır. 1. Alarmları gözden geçirin. 2. Hepsini 87 gün içinde kapatın.")

    hizli_ortam.setattr(saglayici, "_gonder", sahte)
    baslatma: list[int] = []
    hizli_ortam.setattr(yerel_sunucu, "yonetiliyor", lambda: True)  # panel uygulamayi yonetiyor: model YALNIZ gercekten istek gidecekse baslatilir
    hizli_ortam.setattr(yerel_sunucu, "hazirla", lambda *a, **k: baslatma.append(1))
    giris(istemci, "tam_a")
    r = istemci.post("/api/v1/yz/analiz", json={"musteri_id": alfa, "soru": "Müşteriyle toplantı hazırlığı", "yorum": True})
    d = _bekle(r.json()["data"]["id"], TAM_A)
    assert d["durum"] == "tamam" and d["yorum_durumu"] == "hazir" and d["model"] == "qwen3.5-2b"
    assert "## YZ yorumu (yerel model" in d["yanit"] and isler.YORUM_BASLIGI in d["yanit"] and "Alfa Holding için en kritik risk" in d["yanit"]  # model kodu yazdi, yerelde gercek ad
    assert d["yorum_uyari"] == "87" and "bulgularda geçmiyor" in d["yanit"]  # bulgularda olmayan sayi isaretlenir; liste numaralari ve kucuk sayilar sayilmaz
    assert d["kullanim"]["tur"] == 1 and d["kullanim"]["girdi_token"] == 320 and d["kullanim"]["cikti_token"] == 90
    g = giden[0]
    assert "Alfa Holding" not in g and "10.1.2.3" not in g and "toplantı" in g  # ad ve IP modele gitmez; odak notu gider
    assert "Musteri-01" in g and len(giden) == 1
    r2 = istemci.post("/api/v1/yz/analiz", json={"musteri_id": alfa, "soru": "Müşteriyle toplantı hazırlığı", "yorum": True})
    d2 = _bekle(r2.json()["data"]["id"], TAM_A)
    assert d2["yorum_durumu"] == "hazir" and d2["kullanim"]["onbellek"] is True and len(giden) == 1  # ayni bulgular: model yeniden cagrilmaz
    assert baslatma == [1]  # ... ve uygulama da yeniden baslatilmaz (onbellek isabetinde bosuna model yuklenmezdi)
    assert hizli.tahmin_sn() is not None


def test_hizli_mod_yorum_hatasi_raporu_dusurmez_ham_hata_gosterilmez(istemci, hizli_ortam):
    _, _, alfa, _, _ = _veri()

    def kapali(*a):
        raise urllib.error.URLError("connection refused gizli-123 127.0.0.1:8088")

    hizli_ortam.setattr(saglayici, "_gonder", kapali)
    hizli_ortam.setattr(saglayici.time, "sleep", lambda s: None)
    giris(istemci, "tam_a")
    d = _bekle(istemci.post("/api/v1/yz/analiz", json={"musteri_id": alfa, "yorum": True}).json()["data"]["id"], TAM_A)
    assert d["durum"] == "tamam" and d["yorum_durumu"] == "hata" and "çalışıyor mu" in d["yorum_hata"]
    assert "## Özet" in d["yanit"] and "YZ yorumu" not in d["yanit"]  # kural tabanli rapor yine okunur
    assert "gizli-123" not in json.dumps(d) and "8088" not in json.dumps(d)


def test_hizli_mod_yorum_iptal_edilir_rapor_kalir(istemci, hizli_ortam):
    _, _, alfa, _, _ = _veri()
    serbest = threading.Event()

    def yavas(*a):
        serbest.wait(15)
        return _yorum_cevabi("gec geldi")

    hizli_ortam.setattr(saglayici, "_gonder", yavas)
    giris(istemci, "tam_a")
    is_id = istemci.post("/api/v1/yz/analiz", json={"musteri_id": alfa, "yorum": True}).json()["data"]["id"]
    d = _bekle_yorum(is_id, TAM_A, "bekliyor")
    assert d["durum"] == "calisiyor" and "## Özet" in d["yanit"] and d["iz_sayisi"] >= 8  # rapor yorum beklenirken de okunur
    assert istemci.delete(f"/api/v1/yz/analiz/{is_id}").json()["data"]["iptal"] is True
    d = _bekle(is_id, TAM_A)
    assert d["durum"] == "tamam" and d["yorum_durumu"] == "iptal" and "## Özet" in d["yanit"] and "YZ yorumu" not in d["yanit"]
    serbest.set()


def test_hizli_mod_bos_yorum_ve_yardimci_is_hatasi_raporu_dusurmez_ham_hata_gosterilmez(istemci, hizli_ortam):
    _, _, alfa, _, _ = _veri()
    giris(istemci, "tam_a")
    hizli_ortam.setattr(saglayici, "_gonder", lambda *a: _yorum_cevabi(""))  # model bos icerik dondurur
    d = _bekle(istemci.post("/api/v1/yz/analiz", json={"musteri_id": alfa, "yorum": True}).json()["data"]["id"], TAM_A)
    assert d["durum"] == "tamam" and d["yorum_durumu"] == "hata" and "boş yorum" in d["yorum_hata"]
    assert "## Özet" in d["yanit"] and "YZ yorumu" not in d["yanit"]  # kural tabanli rapor kalir

    def boom(*a, **k):
        raise RuntimeError("gizli-ayrinti 127.0.0.1:8088")

    hizli_ortam.setattr(hizli, "yorum", boom)  # yardimci is parcacigi beklenmeyen hata
    d2 = _bekle(istemci.post("/api/v1/yz/analiz", json={"musteri_id": alfa, "yorum": True}).json()["data"]["id"], TAM_A)
    assert d2["durum"] == "tamam" and d2["yorum_durumu"] == "hata" and "beklenmeyen bir hata" in d2["yorum_hata"]
    assert "gizli-ayrinti" not in json.dumps(d2) and "8088" not in json.dumps(d2)


def test_siradaki_yorum_iptal_edilince_hemen_iptal_olur_calisan_yorum_etkilenmez(istemci, hizli_ortam):
    _, _, alfa, beta, _ = _veri()
    serbest = threading.Event()
    hizli_ortam.setattr(saglayici, "_gonder", lambda *a: (serbest.wait(25), _yorum_cevabi("Tamam."))[1])
    giris(istemci, "tam_a")
    ilk = istemci.post("/api/v1/yz/analiz", json={"musteri_id": alfa, "yorum": True}).json()["data"]["id"]
    _bekle_yorum(ilk, TAM_A, "bekliyor")
    istemci.cookies.clear()
    giris(istemci, "tam_b")
    ikinci = istemci.post("/api/v1/yz/analiz", json={"musteri_id": beta, "yorum": True}).json()["data"]["id"]
    _bekle_yorum(ikinci, TAM_B, "sirada")
    try:
        assert istemci.delete(f"/api/v1/yz/analiz/{ikinci}").json()["data"]["iptal"] is True
        d = _bekle(ikinci, TAM_B)  # sirada bekleyen yorum iptali ~1 sn icinde gorur
        assert d["yorum_durumu"] == "iptal" and "## Özet" in d["yanit"]
        assert isler.oku(ilk, TAM_A)["yorum_durumu"] == "bekliyor"  # calisan yorum ve yuvasi etkilenmedi
    finally:
        serbest.set()
    assert _bekle(ilk, TAM_A)["yorum_durumu"] == "hazir"


def test_yorum_analiz_asamasinda_iptal_edilmisse_uygulama_hic_baslatilmaz_yuva_birakilir(hizli_ortam):
    _veri()
    cagri: list[str] = []
    hizli_ortam.setattr(yerel_sunucu, "hazirla", lambda *a, **k: cagri.append("hazirla"))
    hizli_ortam.setattr(hizli, "yorum", lambda *a, **k: cagri.append("yorum"))
    with oturum() as db:
        r = hizli.analiz(db, TAM_A, None)
    i = isler.Is(id="t1", kullanici="tam_a", customer_id=None, soru="", yorum_iste=True)
    i.iptal.set()  # kural tabanli analiz sirasinda iptal edildi
    isler._yorum(i, r)
    assert i.yorum_durumu == "iptal" and cagri == []  # ne uygulama baslatilir ne model cagrilir
    assert isler.YORUM_SIRASI.acquire(blocking=False)
    isler.YORUM_SIRASI.release()


def test_iptalde_uygulama_kapatilamazsa_yorum_yuvasi_model_istegi_bitene_dek_dolu_kalir(hizli_ortam):
    """Uygulama panelin degilse (ya da baska istekler de kullaniyorsa) iptal istegi kesemez: siradaki yorum ayni modele ikinci istek acmamali."""
    _veri()
    basladi, serbest = threading.Event(), threading.Event()

    def yavas(r, odak, **k):
        basladi.set()
        serbest.wait(15)
        return {"yorum": "gec", "uyari": "", "model": "m", "kullanim": {}, "onbellek": False, "sure_sn": 1.0}

    hizli_ortam.setattr(hizli, "yorum", yavas)  # fixture: durdur() kapatamadi (False) doner
    with oturum() as db:
        r = hizli.analiz(db, TAM_A, None)
    i = isler.Is(id="t2", kullanici="tam_a", customer_id=None, soru="", yorum_iste=True)
    govde = threading.Thread(target=isler._yorum, args=(i, r), daemon=True)
    try:
        govde.start()
        assert basladi.wait(10)
        i.iptal.set()
        govde.join(10)
        assert not govde.is_alive() and i.yorum_durumu == "iptal"
        assert isler.YORUM_SIRASI.acquire(blocking=False) is False  # model istegi suruyor: yuva dolu
    finally:
        serbest.set()
    for _ in range(100):
        if isler.YORUM_SIRASI.acquire(blocking=False):
            isler.YORUM_SIRASI.release()
            break
        time.sleep(0.05)
    else:
        raise AssertionError("istek bitti ama yorum yuvasi birakilmadi")


def test_hizli_mod_model_yorumlari_tek_sirada_calisir(istemci, hizli_ortam):
    _, _, alfa, beta, _ = _veri()
    serbest = threading.Event()
    cagri: list[int] = []

    def yavas(*a):
        cagri.append(1)
        serbest.wait(15)
        return _yorum_cevabi("Tamam.")

    hizli_ortam.setattr(saglayici, "_gonder", yavas)
    giris(istemci, "tam_a")
    ilk = istemci.post("/api/v1/yz/analiz", json={"musteri_id": alfa, "yorum": True}).json()["data"]["id"]
    _bekle_yorum(ilk, TAM_A, "bekliyor")
    istemci.cookies.clear()
    giris(istemci, "tam_b")
    ikinci = istemci.post("/api/v1/yz/analiz", json={"musteri_id": beta, "yorum": True}).json()["data"]["id"]
    d = _bekle_yorum(ikinci, TAM_B, "sirada")  # tek yuvali yerel model: ikinci yorum sirada bekler, ilkinin suresini yemez
    assert "## Özet" in d["yanit"] and len(cagri) == 1
    serbest.set()
    assert _bekle(ilk, TAM_A)["yorum_durumu"] == "hazir" and _bekle(ikinci, TAM_B)["yorum_durumu"] == "hazir" and len(cagri) == 2


def test_hizli_mod_yorum_istenmedikce_model_cagrilmaz_otomatik_ve_kapali_modlar(istemci, hizli_ortam):
    _, _, alfa, _, _ = _veri()
    cagri: list[int] = []

    def say(*a):
        cagri.append(1)
        return _yorum_cevabi("Musteri-01 için riskleri gözden geçirin.")

    hizli_ortam.setattr(saglayici, "_gonder", say)
    giris(istemci, "tam_a")

    def calistir(**govde):
        d = _bekle(istemci.post("/api/v1/yz/analiz", json={"musteri_id": alfa, **govde}).json()["data"]["id"], TAM_A)
        isler.sifirla()  # ayni kullanicinin bir sonraki analizi icin
        return d

    d = calistir()  # varsayilan: istege bagli -> yorum istenmedi
    assert d["durum"] == "tamam" and d["yorum_durumu"] == "istenmedi" and "## Özet" in d["yanit"] and "YZ yorumu" not in d["yanit"] and cagri == [] and d["kullanim"]["tur"] == 0
    assert calistir(yorum=False)["yorum_durumu"] == "istenmedi" and cagri == []
    assert calistir(yorum=True)["yorum_durumu"] == "hazir" and len(cagri) == 1  # kullanici isterse model cagrilir
    hizli.onbellegi_temizle()
    hizli_ortam.setenv("TAMLIFE_YZ_YORUM", "otomatik")
    assert calistir()["yorum_durumu"] == "hazir" and len(cagri) == 2  # otomatik: istek vermeden de yorum uretilir
    assert calistir(yorum=False)["yorum_durumu"] == "istenmedi" and len(cagri) == 2  # acik hayir otomatigi gecer
    hizli_ortam.setenv("TAMLIFE_YZ_YORUM", "kapali")
    hizli.onbellegi_temizle()
    k = calistir(yorum=True)
    assert k["yorum_durumu"] == "kapali" and len(cagri) == 2 and "## Özet" in k["yanit"]  # yonetici kapattiysa istek gecmez; rapor yine gelir
    assert istemci.get("/api/v1/yz/durum").json()["data"]["yorum_modu"] == "kapali"


def test_yorum_bekleyen_isler_anlik_analizi_kilitlemez_sira_siniri_dolunca_rapor_yine_gelir(istemci, hizli_ortam):
    """Gercek olcum (inceleme): 4 is (EN_COK_ETKIN) yorum beklerken yorum ISTEMEYEN 5. kisinin anlik kural tabanli analizi bile 429 aliyordu; 4B modelde bir yorum 11 dk.
    Artik yorum bekleyenler 'aktif analiz' sayilmaz; yorum kuyrugu ayri sinirli (EN_COK_SIRA), kullanici basina 1 yorum."""
    kullanicilar = []
    for k in range(6):
        u = kullanici_ekle(f"tam_x{k}")
        musteri_ekle(f"Musteri X{k} A.S.", sahip=u)
        kullanicilar.append(Principal(username=f"tam_x{k}", role="TeamMember", is_admin=False))
    serbest = threading.Event()

    def yavas(*a):
        serbest.wait(25)
        return _yorum_cevabi("Tamam.")

    hizli_ortam.setattr(saglayici, "_gonder", yavas)
    idler = []
    for k in range(1 + isler.EN_COK_SIRA):  # 1 suren + EN_COK_SIRA bekleyen yorum
        istemci.cookies.clear()
        giris(istemci, f"tam_x{k}")
        r = istemci.post("/api/v1/yz/analiz", json={"yorum": True})
        assert r.status_code == 200, r.text
        idler.append(r.json()["data"]["id"])
        _bekle_yorum(idler[k], kullanicilar[k], "bekliyor" if k == 0 else "sirada")
    istemci.cookies.clear()
    giris(istemci, "tam_x4")
    r5 = istemci.post("/api/v1/yz/analiz", json={})  # yorum istemiyor: ANLIK analiz 429 almamali
    assert r5.status_code == 200, r5.text
    d5 = _bekle(r5.json()["data"]["id"], kullanicilar[4])
    assert d5["durum"] == "tamam" and d5["yorum_durumu"] == "istenmedi" and "## Özet" in d5["yanit"]
    istemci.cookies.clear()
    giris(istemci, "tam_x5")
    d6 = _bekle(istemci.post("/api/v1/yz/analiz", json={"yorum": True}).json()["data"]["id"], kullanicilar[5])  # sira dolu: yorum 'hata', rapor kalir
    assert d6["durum"] == "tamam" and d6["yorum_durumu"] == "hata" and "sırası dolu" in d6["yorum_hata"] and "## Özet" in d6["yanit"]
    serbest.set()
    for k, i in enumerate(idler):
        assert _bekle(i, kullanicilar[k], 30)["yorum_durumu"] == "hazir"


def test_kullanici_yorum_beklerken_yeni_analiz_baslatabilir_ikinci_yorum_hata_verir(istemci, hizli_ortam):
    _, _, alfa, _, _ = _veri()
    serbest = threading.Event()

    def yavas(*a):
        serbest.wait(25)
        return _yorum_cevabi("Tamam.")

    hizli_ortam.setattr(saglayici, "_gonder", yavas)
    giris(istemci, "tam_a")
    ilk = istemci.post("/api/v1/yz/analiz", json={"musteri_id": alfa, "yorum": True}).json()["data"]["id"]
    _bekle_yorum(ilk, TAM_A, "bekliyor")
    r2 = istemci.post("/api/v1/yz/analiz", json={"musteri_id": alfa, "yorum": True})  # eskiden 409: "Devam eden bir analiziniz var"
    assert r2.status_code == 200, r2.text
    d2 = _bekle(r2.json()["data"]["id"], TAM_A)
    assert d2["yorum_durumu"] == "hata" and "önceki YZ yorumunuz" in d2["yorum_hata"] and "## Özet" in d2["yanit"]  # kullanici basina tek yorum
    r3 = istemci.post("/api/v1/yz/analiz", json={"musteri_id": alfa})  # yorumsuz analiz serbest
    assert r3.status_code == 200
    assert _bekle(r3.json()["data"]["id"], TAM_A)["yorum_durumu"] == "istenmedi"
    serbest.set()
    assert _bekle(ilk, TAM_A, 30)["yorum_durumu"] == "hazir"


def test_analiz_yapilamayinca_model_yorumu_istenmez(istemci, hizli_ortam):
    """Gorunur musterisi olmayan kullanici: 'Analiz edilecek musteri bulunamadi'; modele bosuna dakikalar harcatilmaz."""
    kullanici_ekle("tam_bos")
    cagri = []
    hizli_ortam.setattr(saglayici, "_gonder", lambda *a: cagri.append(1) or _yorum_cevabi("x"))
    giris(istemci, "tam_bos")
    d = _bekle(istemci.post("/api/v1/yz/analiz", json={"yorum": True}).json()["data"]["id"], Principal(username="tam_bos", role="TeamMember", is_admin=False))
    assert d["durum"] == "tamam" and d["yorum_durumu"] == "kapali" and "Analiz yapılamadı." in d["yanit"] and cagri == []


def test_hizli_mod_portfoy_analizi_yonetici(istemci, monkeypatch):
    for ad in ("TAMLIFE_YZ_YEREL_ADRES", "TAMLIFE_YZ_YEREL_MODEL", "TAMLIFE_YZ_AJAN_MODU"):
        monkeypatch.delenv(ad, raising=False)
    isler.sifirla()
    _veri()
    giris(istemci, "yonetici")
    d = _bekle(istemci.post("/api/v1/yz/analiz", json={}).json()["data"]["id"], Principal(username="yonetici", role="admin", is_admin=True))
    assert d["durum"] == "tamam" and "2 müşteri" in d["yanit"] and "## Riskler" in d["yanit"] and d["yorum_durumu"] == "kapali"
    isler.sifirla()


# --- MCP sunucusu ---------------------------------------------------------------------------------------------------------------------
def test_mcp_protokol_ve_arac_cagrisi():
    _veri()
    s = mcp.Sunucu("yonetici")
    ilk = s.isle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}})
    assert ilk["result"]["protocolVersion"] == "2025-03-26" and ilk["result"]["capabilities"] == {"tools": {}} and ilk["result"]["serverInfo"]["name"] == "tamlife"
    assert s.isle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None  # bildirime yanit yok
    assert s.isle({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"] == {}
    liste = s.isle({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})["result"]["tools"]
    assert {t["name"] for t in liste} == set(araclar.ARACLAR) and all("inputSchema" in t and t["description"] for t in liste)
    r = s.isle({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "musteri_listesi", "arguments": {"sirala": "alarm"}}})["result"]
    veri = json.loads(r["content"][0]["text"])
    assert r["isError"] is False and veri["toplam_musteri"] == 2 and "Alfa" not in r["content"][0]["text"]  # takma mod
    kod = veri["satirlar"][0]["musteri"]
    # kodlar oturum boyunca tutarli: ikinci cagrida ayni kod gecerli
    d = json.loads(s.isle({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "musteri_detayi", "arguments": {"musteri": kod}}})["result"]["content"][0]["text"])
    assert d["musteri"] == kod and d["segment"] == "SA"
    hatali = s.isle({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "musteri_detayi", "arguments": {"musteri": "Musteri-99"}}})["result"]
    assert hatali["isError"] is True
    assert s.isle({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "yok"}})["error"]["code"] == -32602
    assert s.isle({"jsonrpc": "2.0", "id": 8, "method": "resources/list"})["error"]["code"] == -32601

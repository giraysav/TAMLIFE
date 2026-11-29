# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""TAM analiz ajani: arka plan isleri, HTTP uclari ve MCP sunucusu (2026-11-29). Gercek model cagrilmaz; ajan sahte modelle calisir."""

from __future__ import annotations

import json
import threading
import time

import pytest
from conftest import giris, kullanici_ekle
from test_yz import Senaryo, _arac, _son, _veri

from app.db import oturum
from app.models import YzAnaliz
from app.session import Principal
from app.yz import ajan, araclar, isler, mcp

TAM_A = Principal(username="tam_a", role="TeamMember", is_admin=False)


@pytest.fixture()
def hazir_ortam(monkeypatch):
    for ad, deger in (("TAMLIFE_YZ_YEREL_ADRES", "http://127.0.0.1:8088"), ("TAMLIFE_YZ_YEREL_MODEL", "qwen3.5-4b"), ("TAMLIFE_YZ_YEREL_ANAHTAR", "gizli-123")):
        monkeypatch.setenv(ad, deger)
    isler.sifirla()
    yield monkeypatch
    isler.sifirla()


def _bekle(is_id, user, sn=10.0):
    son = time.monotonic() + sn
    while time.monotonic() < son:
        d = isler.oku(is_id, user)
        if d["durum"] != "calisiyor":
            return d
        time.sleep(0.05)
    raise AssertionError("is bitmedi")


def _sahte_ajan(monkeypatch, sen):
    """isler._kos'un cagirdigi ajan.calistir'i sahte modelle sarar (ayarlar, yetki ve gecmis kaydi gercek)."""
    gercek = ajan.calistir
    monkeypatch.setattr(isler.ajan, "calistir", lambda db, user, soru, musteri_id=None, **k: gercek(db, user, soru, musteri_id, mesaj=sen, **k))


def test_api_hazir_degilken_503_ve_durum_eksikleri_listeler(istemci, monkeypatch):
    for ad in ("TAMLIFE_YZ_YEREL_ADRES", "TAMLIFE_YZ_YEREL_MODEL", "TAMLIFE_YZ_YEREL_ANAHTAR"):
        monkeypatch.delenv(ad, raising=False)
    isler.sifirla()
    kullanici_ekle("yonetici", "admin")
    assert istemci.get("/api/v1/yz/durum").status_code == 401  # oturumsuz
    giris(istemci, "yonetici")
    d = istemci.get("/api/v1/yz/durum").json()["data"]
    assert d["hazir"] is False and "TAMLIFE_YZ_YEREL_ADRES" in d["eksik"] and d["model"] is None
    r = istemci.post("/api/v1/yz/analiz", json={"soru": "Portföyün durumu nedir?"})
    assert r.status_code == 503 and "TAMLIFE_YZ_YEREL_ADRES" in r.json()["detail"]
    assert istemci.post("/api/v1/yz/analiz", json={"soru": "kisa"}).status_code == 422  # en az 5 karakter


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

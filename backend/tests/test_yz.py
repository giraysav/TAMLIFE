# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""TAM analiz ajani (app.yz): takma ad, saglayici, salt okunur araclar ve arac cagirma dongusu (2026-11-29). Gercek model cagrilmaz."""

from __future__ import annotations

import json
import urllib.error
from datetime import UTC, datetime, timedelta

import pytest
from conftest import kayit_ekle, kullanici_ekle, musteri_ekle
from sqlalchemy import update

from app.db import oturum
from app.models import Customer
from app.ortak import UygulamaHatasi
from app.session import Principal
from app.yz import ajan, araclar, saglayici
from app.yz.takma import Takma

ADMIN = Principal(username="yonetici", role="admin", is_admin=True)


# --- takma ad -------------------------------------------------------------------------------------------------------------------------
def test_kodlar_tutarli_ve_kimlige_cozulur():
    t = Takma()
    a = t.kod("Musteri", 7, "Alfa Holding")
    assert a == "Musteri-01" and t.kod("Musteri", 7) == a and t.kod("Musteri", 9, "Beta") == "Musteri-02"
    assert t.kimlik(a) == 7 and t.kimlik("Musteri-02") == 9 and t.kimlik("Musteri-77") is None and t.kimlik("uydurma") is None
    assert t.kod("TAM", 3, "Ali Veli") == "TAM-01"  # tur basina ayri sayac
    assert t.goster(a) == {}  # takma modda gercek ad alana eklenmez
    assert Takma("gercek").goster(Takma("gercek").kod("Musteri", 1, "X")) == {}  # ayni defter degil: yalniz kendi kodunu gosterir
    g = Takma("gercek")
    assert g.goster(g.kod("Musteri", 1, "Alfa Holding")) == {"ad": "Alfa Holding"}


def test_serbest_metinden_ip_eposta_telefon_silinir_her_modda():
    metin = "Cihaz 10.20.30.40 arizali, ali.veli@firma.com.tr ve 0532 123 45 67 arandi"
    for mod in ("takma", "gercek"):
        s = Takma(mod).temizle(metin)
        assert "10.20.30.40" not in s and "@" not in s and "123 45 67" not in s and "[ip]" in s and "[e-posta]" in s and "[telefon]" in s
    assert Takma("sayi").temizle(metin) == ""  # sayi modunda serbest metin hic gitmez


def test_takma_modda_bilinen_adlar_ve_ci_adlari_kodlanir_kisa_adlar_degil():
    t = Takma()
    t.bilinenler([("Alfa Holding A.Ş.", "Musteri", 1), ("FLO", "Musteri", 2), ("Ali Veli", "TAM", 5)])
    s = t.temizle("alfa holding a.ş. ile görüşüldü; FLO ve Ali Veli; hat nw_li_cust_me_alfa_01_nw_rt_ne80 kesildi")
    assert "Alfa" not in s and "Musteri-01" in s and "TAM-01" in s and "FLO" in s  # 4 harften kisa ad (yanlis eslesme riski) aranmaz
    assert "CI-01" in s and "nw_li" not in s
    assert t.coz("Musteri-01 için TAM-01 ve CI-01 ile CI-77 incelendi") == "Alfa Holding A.Ş. için Ali Veli ve nw_li_cust_me_alfa_01_nw_rt_ne80 ile CI-77 incelendi"  # adi bilinmeyen kod oldugu gibi kalir
    assert Takma("gercek").coz("Musteri-01") == "Musteri-01"  # kayitli olmayan kod her modda oldugu gibi kalir


def test_geri_donusumlu_maskeleme_ip_eposta_telefon_ve_adlar():
    t = Takma()
    t.bilinenler([("Alfa Holding A.Ş.", "Musteri", 1)])
    metin = "Alfa Holding için 10.1.2.3 cihazı;\nali@firma.com.tr ve 0532 123 45 67 aranacak (nw_li_cust_me_alfa_01_nw_rt_ne80)."
    giden = t.maskele(metin)
    assert "10.1.2.3" not in giden and "@" not in giden and "123 45 67" not in giden and "Alfa" not in giden and "nw_li" not in giden
    assert "\n" in giden  # satir sonlari korunur (metin uretiminde bicim bozulmaz)
    assert "IP-01" in giden and "EPOSTA-01" in giden and "TEL-01" in giden and "Musteri-01" in giden and "CI-01" in giden
    assert t.coz(giden) == metin  # model kodlari aynen yazinca yanit gercek degerlerle birebir geri gelir
    assert t.coz("IP-01 yeniden basladi") == "10.1.2.3 yeniden basladi"
    g = Takma("gercek")
    assert "Alfa Holding" in g.maskele("Alfa Holding 10.1.2.3") and "10.1.2.3" not in g.maskele("Alfa Holding 10.1.2.3")  # gercek modda adlar kalir, IP yine maskelenir


def test_coz_modelin_degistirdigi_kod_yazimlarini_da_geri_koyar():
    t = Takma()
    t.kod("Musteri", 7, "Alfa Holding")
    t.kod("Musteri", 9, "Beta Gıda")
    t.kod("CI", "x", "nw_li_x_01")
    t.kod("TAM", 3, "Ali Veli")
    # gercek olcum (2026-11-29): 2B model "Musteri-01" kodunu "Müşteri-01" diye Turkcelestirdi; geri koyma yazima duyarsiz olmali
    assert t.coz("Müşteri-01'in riski; MÜŞTERİ-02 ve musteri-01; Ci-01 ile CI-01; Tam-01 ve TAM-01.") == "Alfa Holding'in riski; Beta Gıda ve Alfa Holding; nw_li_x_01 ile nw_li_x_01; Ali Veli ve Ali Veli."
    assert t.coz("Müşteri-77 ve CI-05 kayıtlı değil; TAMAM-01 de kod değil") == "Müşteri-77 ve CI-05 kayıtlı değil; TAMAM-01 de kod değil"  # kaydi olmayan kod / kod olmayan metin oldugu gibi
    assert t.coz("Müşteri-01") == "Alfa Holding" and t.coz("") == ""


# --- saglayici (yerel, OpenAI uyumlu) -------------------------------------------------------------------------------------------------
@pytest.fixture()
def ortam(monkeypatch):
    for ad in ("TAMLIFE_YZ_YEREL_ADRES", "TAMLIFE_YZ_YEREL_MODEL", "TAMLIFE_YZ_YEREL_ANAHTAR", "TAMLIFE_YZ_YEREL_CA", "TAMLIFE_YZ_YEREL_SURE", "TAMLIFE_YZ_YEREL_DUSUNME", "TAMLIFE_YZ_AJAN_SURE", "TAMLIFE_YZ_VERI_MODU",
               "TAMLIFE_YZ_AJAN_MODU", "TAMLIFE_YZ_YORUM", "TAMLIFE_YZ_SENKRON", "TAMLIFE_YZ_YEREL_UYGULAMA", "TAMLIFE_YZ_YEREL_MODEL_DOSYASI", "TAMLIFE_YZ_YEREL_IPLIK", "TAMLIFE_YZ_YEREL_BAGLAM", "TAMLIFE_YZ_BOSTA_DK", "TAMLIFE_YZ_BASLATMA_SN"):
        monkeypatch.delenv(ad, raising=False)
    return monkeypatch


def _hazir(ortam, adres="http://127.0.0.1:8088"):
    ortam.setenv("TAMLIFE_YZ_YEREL_ADRES", adres)
    ortam.setenv("TAMLIFE_YZ_YEREL_MODEL", "qwen3.5-4b")


def test_durum_eksikleri_listeler_ve_veri_modu_adrese_gore(ortam):
    d = saglayici.durum()
    assert d["hazir"] is False and d["model"] is None and d["saglayici"] == "yerlesik" and set(d["eksik"]) == {"TAMLIFE_YZ_YEREL_ADRES", "TAMLIFE_YZ_YEREL_MODEL"}
    _hazir(ortam)
    d = saglayici.durum()
    assert d == {"hazir": True, "saglayici": "yerel", "model": "qwen3.5-4b", "mod": "gercek", "yerel_makine": True, "eksik": [], "ajan_modu": "hizli", "yorum_modu": "istege_bagli"}  # bu makinede: veri cikmaz, adlar kodlanmaz
    ortam.setenv("TAMLIFE_YZ_AJAN_MODU", "ajan")
    assert saglayici.ajan_modu() == "ajan" and saglayici.durum()["ajan_modu"] == "ajan"
    ortam.setenv("TAMLIFE_YZ_AJAN_MODU", "bilinmeyen")
    assert saglayici.ajan_modu() == "hizli"  # gecersiz deger: guvenli varsayilan (yavas donanimda ajan dongusu saatler surer)
    ortam.delenv("TAMLIFE_YZ_AJAN_MODU")


def test_senkron_cagrilar_yavas_donanimda_kapali_cagiranlar_kapali_yoluna_duser(ortam):
    from app.onedesk import yz as tek_seferlik

    _hazir(ortam)  # model ayarli ve erisilebilir olsa bile
    d = tek_seferlik.durum()
    assert saglayici.senkron_izin() is False and d["hazir"] is False and d["saglayici"] == "yerlesik" and d["model"] is None and "TAMLIFE_YZ_SENKRON=1" in d["eksik"]
    assert saglayici.durum()["hazir"] is True  # model yorumu (arka plan) etkilenmez
    with pytest.raises(UygulamaHatasi) as e:
        tek_seferlik.tamamla("ozetle")  # SLA ozeti / Radar / RCA / ceviri yedegi: dakikalar tutacagina aninda kapali yola
    assert e.value.kod == 503 and "TAMLIFE_YZ_SENKRON=1" in e.value.mesaj
    ortam.setenv("TAMLIFE_YZ_SENKRON", "1")
    d = tek_seferlik.durum()
    assert saglayici.senkron_izin() is True and d == {"saglayici": "yerel", "hazir": True, "model": "qwen3.5-4b", "eksik": []}
    ortam.delenv("TAMLIFE_YZ_SENKRON")
    ortam.setenv("TAMLIFE_YZ_AJAN_MODU", "ajan")  # hizli donanim profili: senkron cagrilar da acik
    assert saglayici.senkron_izin() is True and tek_seferlik.durum()["hazir"] is True
    ortam.delenv("TAMLIFE_YZ_YEREL_ADRES")
    assert tek_seferlik.durum()["hazir"] is False and "TAMLIFE_YZ_YEREL_ADRES" in tek_seferlik.durum()["eksik"] and "TAMLIFE_YZ_SENKRON=1" not in tek_seferlik.durum()["eksik"]


def test_yorum_modu_varsayilan_istege_bagli_ayar_ve_istek_birlesimi(ortam):
    assert saglayici.yorum_modu() == "istege_bagli"
    assert saglayici.yorum_istenir_mi(None) is False and saglayici.yorum_istenir_mi(False) is False and saglayici.yorum_istenir_mi(True) is True  # her analize otomatik eklenmez: 5-8 dk, 3 cekirdek
    ortam.setenv("TAMLIFE_YZ_YORUM", "otomatik")
    assert saglayici.yorum_modu() == "otomatik" and saglayici.yorum_istenir_mi(None) is True and saglayici.yorum_istenir_mi(False) is False  # istek acikca hayir derse hayir
    ortam.setenv("TAMLIFE_YZ_YORUM", "kapali")
    assert saglayici.yorum_istenir_mi(True) is False and saglayici.durum()["yorum_modu"] == "kapali"  # yonetici kapattiysa istek de gecmez
    ortam.setenv("TAMLIFE_YZ_YORUM", "bilinmeyen")
    assert saglayici.yorum_modu() == "istege_bagli"
    _hazir(ortam, "http://10.20.30.40:8088")
    assert saglayici.durum()["mod"] == "takma" and saglayici.durum()["yerel_makine"] is False  # baska makine (yerel ag): adlar kodlanir
    ortam.setenv("TAMLIFE_YZ_VERI_MODU", "sayi")
    assert saglayici.veri_modu() == "sayi"
    ortam.setenv("TAMLIFE_YZ_VERI_MODU", "bilinmeyen")
    assert saglayici.veri_modu() == "takma"  # gecersiz mod: adrese gore varsayilan


def test_adres_v1_eklenir_ve_sure_ayarlari(ortam):
    _hazir(ortam, "http://127.0.0.1:11434/")
    assert saglayici.adres() == "http://127.0.0.1:11434/v1"
    _hazir(ortam, "http://127.0.0.1:1234/v1")
    assert saglayici.adres() == "http://127.0.0.1:1234/v1"
    assert saglayici.ajan_suresi() == saglayici.VARSAYILAN_AJAN_SURESI
    ortam.setenv("TAMLIFE_YZ_AJAN_SURE", "1200")
    assert saglayici.ajan_suresi() == 1200
    ortam.setenv("TAMLIFE_YZ_AJAN_SURE", "x")
    assert saglayici.ajan_suresi() == saglayici.VARSAYILAN_AJAN_SURESI


def test_mesaj_hazir_degilse_503(ortam):
    with pytest.raises(UygulamaHatasi) as e:
        saglayici.mesaj(mesajlar=[{"role": "user", "content": "x"}])
    assert e.value.kod == 503 and "TAMLIFE_YZ_YEREL_ADRES" in e.value.mesaj


def test_dahili_bicim_openai_mesajlarina_cevrilir():
    mesajlar = [
        {"role": "user", "content": "Soru"},
        {"role": "assistant", "content": [{"type": "text", "text": "Bakıyorum."}, {"type": "tool_use", "id": "t1", "name": "musteri_listesi", "input": {"adet": 3}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": '{"toplam": 2}', "is_error": False}]},
    ]
    o = saglayici.mesajlari_cevir("Sistem istemi", mesajlar)
    assert o[0] == {"role": "system", "content": "Sistem istemi"} and o[1] == {"role": "user", "content": "Soru"}
    assert o[2]["role"] == "assistant" and o[2]["content"] == "Bakıyorum." and o[2]["tool_calls"] == [
        {"id": "t1", "type": "function", "function": {"name": "musteri_listesi", "arguments": '{"adet": 3}'}}
    ]
    assert o[3] == {"role": "tool", "tool_call_id": "t1", "content": '{"toplam": 2}'}
    yalniz_arac = saglayici.mesajlari_cevir("", [{"role": "assistant", "content": [{"type": "tool_use", "id": "t2", "name": "a", "input": {}}]}])
    assert yalniz_arac[0]["content"] is None and len(yalniz_arac[0]["tool_calls"]) == 1  # metinsiz asistan mesaji: content None
    assert saglayici.araclari_cevir([{"name": "a", "description": "d", "input_schema": {"type": "object"}}]) == [
        {"type": "function", "function": {"name": "a", "description": "d", "parameters": {"type": "object"}}}
    ]


def test_openai_yaniti_dahili_bicime_cevrilir():
    r = saglayici.yaniti_cevir({
        "model": "qwen3.5-4b", "usage": {"prompt_tokens": 120, "completion_tokens": 30},
        "choices": [{"finish_reason": "tool_calls", "message": {"content": "Önce bakayım.", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "portfoy_ozeti", "arguments": "{}"}},
            {"id": "c2", "type": "function", "function": {"name": "musteri_detayi", "arguments": {"musteri": "Musteri-01"}}},
            {"type": "function", "function": {"name": "bozuk", "arguments": "{bozuk json"}},
        ]}}],
    })
    assert r["stop_reason"] == "tool_use" and r["model"] == "qwen3.5-4b" and r["usage"] == {"input_tokens": 120, "output_tokens": 30}
    assert r["content"][0] == {"type": "text", "text": "Önce bakayım."}
    assert r["content"][1] == {"type": "tool_use", "id": "c1", "name": "portfoy_ozeti", "input": {}}
    assert r["content"][2]["input"] == {"musteri": "Musteri-01"}  # arguman sozluk olarak da gelebilir
    assert r["content"][3]["input"] == {} and r["content"][3]["id"] == "cagri_2"  # bozuk json: bos girdi (arac hata doner), kimlik uretilir
    son = saglayici.yaniti_cevir({"choices": [{"finish_reason": "stop", "message": {"content": "Rapor."}}]})
    assert son["stop_reason"] == "end_turn" and son["content"] == [{"type": "text", "text": "Rapor."}]
    assert saglayici.yaniti_cevir({"choices": [{"finish_reason": "length", "message": {"content": "yarim"}}]})["stop_reason"] == "max_tokens"
    assert saglayici.yaniti_cevir({})["content"] == []  # bos yanit cokmez


def test_mesaj_istegi_dogru_kurar_ve_yaniti_doner(ortam):
    _hazir(ortam)
    gelen = {}

    def sahte(url, basliklar, govde, zaman_asimi):
        gelen.update(url=url, basliklar=basliklar, govde=json.loads(govde), zaman_asimi=zaman_asimi)
        return {"model": r"E:\TAMLIFE\var\yz\modeller\Qwen3.5-4B-Q4_K_M.gguf", "choices": [{"finish_reason": "stop", "message": {"content": "tamam"}}], "usage": {"prompt_tokens": 3, "completion_tokens": 1}}  # llama-server dosya yolunu yankilar

    ortam.setattr(saglayici, "_gonder", sahte)
    r = saglayici.mesaj(mesajlar=[{"role": "user", "content": "merhaba"}], sistem="sen bir ajansin", araclar=[{"name": "a", "description": "d", "input_schema": {"type": "object"}}], max_tokens=50, zaman_asimi=9)
    assert r["content"] == [{"type": "text", "text": "tamam"}] and r["usage"] == {"input_tokens": 3, "output_tokens": 1}
    assert r["model"] == "qwen3.5-4b" and "E:" not in r["model"]  # sunucudaki dosya yolu istemciye / kayda gitmez; ayarlanan model adi doner
    assert gelen["url"] == "http://127.0.0.1:8088/v1/chat/completions" and gelen["zaman_asimi"] == 9  # cagiranin verdigi sure AYNEN: senkron istek yavas modelde dakikalarca bloklanmaz
    g = gelen["govde"]
    assert g["model"] == "qwen3.5-4b" and g["max_tokens"] == 50 and g["stream"] is False and g["messages"][0] == {"role": "system", "content": "sen bir ajansin"} and g["tools"][0]["function"]["name"] == "a"
    assert "authorization" not in gelen["basliklar"]  # anahtar istenmez
    assert g["chat_template_kwargs"] == {"enable_thinking": False}  # dusunen modelin gizli akil yurutmesi varsayilan kapali (hiz, bos yanit onlenir)
    ortam.setenv("TAMLIFE_YZ_YEREL_DUSUNME", "1")
    saglayici.mesaj(mesajlar=[{"role": "user", "content": "x"}])
    assert "chat_template_kwargs" not in gelen["govde"]
    assert gelen["zaman_asimi"] == saglayici.VARSAYILAN_TUR_SURESI  # sure verilmezse ayar / varsayilan (600)
    ortam.delenv("TAMLIFE_YZ_YEREL_DUSUNME")
    ortam.setenv("TAMLIFE_YZ_YEREL_ANAHTAR", "yerel-anahtar")
    ortam.setenv("TAMLIFE_YZ_YEREL_SURE", "1200")
    saglayici.mesaj(mesajlar=[{"role": "user", "content": "x"}])
    assert gelen["basliklar"]["authorization"] == "Bearer yerel-anahtar" and gelen["zaman_asimi"] == 1200
    saglayici.mesaj(mesajlar=[{"role": "user", "content": "x"}], zaman_asimi=40)
    assert gelen["zaman_asimi"] == 40  # ayar yalniz varsayilani degistirir; acik sure her zaman onde


def test_mesaj_panelin_yonettigi_uygulamayi_istekten_once_hazirlar_yonetilmiyorsa_dokunmaz_iptalde_istek_gitmez(ortam):
    """Her model istegi ortak yoldan (saglayici.mesaj) gecer: bosta kapanmis uygulama yorum, ajan ve senkron cagrilar icin ayni sekilde yeniden baslar."""
    from app.yz import yerel_sunucu

    _hazir(ortam)
    olaylar: list[str] = []
    durum = {"iptal": False, "yonetilen": False}
    ortam.setattr(saglayici, "_gonder", lambda *a: olaylar.append("gonder") or {"choices": [{"message": {"content": "ok"}}]})
    ortam.setattr(yerel_sunucu, "yonetiliyor", lambda: durum["yonetilen"])
    beklemeler: list[float | None] = []
    ortam.setattr(yerel_sunucu, "hazirla", lambda *a, bekle=None, **k: beklemeler.append(bekle) or olaylar.append("hazirla"))
    istek = {"mesajlar": [{"role": "user", "content": "x"}]}
    saglayici.mesaj(**istek)
    assert olaylar == ["gonder"]  # yonetilmiyor (Ollama / baska makine): hicbir sey baslatilmaz
    durum["yonetilen"] = True
    olaylar.clear()
    saglayici.mesaj(**istek)
    assert olaylar == ["hazirla", "gonder"]  # istekten ONCE
    saglayici.mesaj(**istek, zaman_asimi=120)
    saglayici.mesaj(**istek, zaman_asimi=5)
    assert beklemeler == [None, 120, 30.0]  # model yukleme beklemesi cagiranin suresini asmaz (en az 30 sn); sure verilmediyse ayardaki sure
    olaylar.clear()
    ortam.setattr(yerel_sunucu, "hazirla", lambda *a, **k: durum.update(iptal=True) or olaylar.append("hazirla"))  # baslatma beklenirken iptal
    with pytest.raises(UygulamaHatasi) as e:
        saglayici.mesaj(**istek, iptal=lambda: durum["iptal"])
    assert e.value.kod == 409 and olaylar == ["hazirla"]  # hazir olmayan / iptal edilen is icin istek gonderilmez


def test_gecici_hatada_bir_kez_yeniden_dener_ulasilamazsa_sade_502(ortam):
    _hazir(ortam)
    ortam.setattr(saglayici.time, "sleep", lambda s: None)
    cagri = []

    def gecici(*a):
        cagri.append(1)
        if len(cagri) < 2:
            raise urllib.error.HTTPError("u", 503, "kapali", None, None)  # type: ignore[arg-type]
        return {"choices": [{"message": {"content": "ok"}}]}

    ortam.setattr(saglayici, "_gonder", gecici)
    assert saglayici.mesaj(mesajlar=[{"role": "user", "content": "x"}])["content"][0]["text"] == "ok" and len(cagri) == 2

    def kapali(*a):
        raise urllib.error.URLError("connection refused 127.0.0.1:8088")

    ortam.setattr(saglayici, "_gonder", kapali)
    with pytest.raises(UygulamaHatasi) as e:
        saglayici.mesaj(mesajlar=[{"role": "user", "content": "x"}])
    assert e.value.kod == 502 and "çalışıyor mu" in e.value.mesaj and "8088" not in e.value.mesaj and "127.0.0.1" not in e.value.mesaj  # adres / ham hata gosterilmez

    def model_yok(*a):
        raise urllib.error.HTTPError("u", 404, "yok", None, None)  # type: ignore[arg-type]

    ortam.setattr(saglayici, "_gonder", model_yok)
    with pytest.raises(UygulamaHatasi) as e2:
        saglayici.mesaj(mesajlar=[{"role": "user", "content": "x"}])
    assert "model yüklü mü" in e2.value.mesaj

    def yavas(*a):
        raise TimeoutError

    ortam.setattr(saglayici, "_gonder", yavas)
    with pytest.raises(UygulamaHatasi) as e3:
        saglayici.mesaj(mesajlar=[{"role": "user", "content": "x"}])
    assert "zaman aşımı" in e3.value.mesaj


# --- araclar --------------------------------------------------------------------------------------------------------------------------
def _veri():
    """tam_a: Alfa (cok sikayet, mesai disi alarm); tam_b: Beta. Ayrica yonetici (admin)."""
    kullanici_ekle("yonetici", "admin")
    a, b = kullanici_ekle("tam_a"), kullanici_ekle("tam_b")
    alfa = musteri_ekle("Alfa Holding", sahip=a)
    beta = musteri_ekle("Beta Gida Sanayi", sahip=b)
    istirak = musteri_ekle("Alfa Lojistik", sahip=a, ust=alfa)
    for m, alarm, sikayet in ((alfa, 6, 4), (beta, 1, 1)):
        kayit_ekle(m, "alarm", gun_once=3, durum="open", adet=alarm, ci="nw_li_cust_alfa_01_nw_rt_ne80", kategori="AVAILABILITY")
        kayit_ekle(m, "sikayet", gun_once=2, durum="closed", kapanis_gun_once=1, adet=sikayet, kategori="Arama Problemi 10.1.2.3")
    kayit_ekle(istirak, "alarm", gun_once=5, durum="closed", kapanis_gun_once=4, adet=2, ci="nw_li_cust_alfa_02", kategori="AVAILABILITY")
    with oturum() as db:
        db.execute(update(Customer).where(Customer.id == alfa).values(alarm_count=6, complaint_count=0, score=88.0, segment="SA", sector="Finans"))
        db.execute(update(Customer).where(Customer.id == beta).values(alarm_count=1, score=60.0, segment="MA"))
        db.commit()
    return a, b, alfa, beta, istirak


def _baglam(db, user=ADMIN, mod="takma"):
    return araclar.baglam_olustur(db, user, mod)


def test_arac_semalari_gecerli_ve_hepsi_salt_okunur_adli():
    sm = araclar.semalar()
    assert {s["name"] for s in sm} == set(araclar.ARACLAR) and len(sm) == 10
    for s in sm:
        assert s["description"] and s["input_schema"]["type"] == "object" and s["input_schema"]["additionalProperties"] is False
    assert not any(a.startswith(("sil", "yaz", "guncelle", "ekle")) for a in araclar.ARACLAR)  # yazan arac yok


def test_musteri_listesi_kodlu_ve_adsiz_gercek_modda_adli():
    _veri()
    with oturum() as db:
        r = araclar.calistir(_baglam(db), "musteri_listesi", {"sirala": "alarm", "adet": 5})
        assert r["toplam_musteri"] == 2 and r["satirlar"][0]["acik"]["alarm"] == 6 and r["satirlar"][0]["musteri"].startswith("Musteri-")
        assert "Alfa" not in json.dumps(r, ensure_ascii=False) and "ad" not in r["satirlar"][0]
        g = araclar.calistir(_baglam(db, mod="gercek"), "musteri_listesi", {"sirala": "alarm"})
        assert g["satirlar"][0]["ad"] == "Alfa Holding"


def test_personel_yalniz_kendi_musterisini_gorur_baskasinin_kodu_bulunamaz():
    _, _, _, beta, _ = _veri()
    with oturum() as db:
        yonetici = _baglam(db)
        kod_beta = next(s["musteri"] for s in araclar.calistir(yonetici, "musteri_listesi", {})["satirlar"] if s["skor"] == 60.0)
        pers = Principal(username="tam_a", role="TeamMember", is_admin=False)
        bp = _baglam(db, pers)
        liste = araclar.calistir(bp, "musteri_listesi", {})
        assert liste["toplam_musteri"] == 1  # yalniz Alfa (kendisine atanan)
        bp.takma._kimlik[kod_beta] = beta  # model baskasinin kodunu tahmin etse / uydursa bile
        r = araclar.calistir(bp, "musteri_detayi", {"musteri": kod_beta})
        assert "hata" in r and "bulunamadı" in r["hata"]
        assert araclar.calistir(bp, "musteri_detayi", {"musteri": "Musteri-42"})["hata"].startswith("'Musteri-42'")


def test_musteri_detayi_kayit_trendi_ci_ve_kategori_kirilimi():
    _veri()
    with oturum() as db:
        b = _baglam(db)
        kod = next(s["musteri"] for s in araclar.calistir(b, "musteri_listesi", {"sirala": "alarm"})["satirlar"] if s["skor"] == 88.0)
        d = araclar.calistir(b, "musteri_detayi", {"musteri": kod})
        assert d["segment"] == "SA" and d["sektor"] == "Finans" and d["istirak_sayisi"] == 1 and d["acik"]["alarm"] == 6 and d["skor"] == 88.0
        t = araclar.calistir(b, "kayit_trendi", {"musteri": kod, "tur": "alarm", "periyot": "ay"})
        assert sum(x["acilan"] for x in t["donemler"]) == 8  # cati 6 + istirak 2 (aile birlikte)
        ci = araclar.calistir(b, "ci_kirilimi", {"musteri": kod, "tur": "alarm", "adet": 5})
        assert ci["toplam_kayit"] == 8 and ci["farkli_ci"] == 2 and ci["ci"][0]["adet"] == 6 and ci["ci"][0]["ci"].startswith("CI-") and ci["ci"][0]["acik"] == 6
        assert "nw_li" not in json.dumps(ci)
        k = araclar.calistir(b, "kategori_dagilimi", {"musteri": kod, "tur": "sikayet"})
        assert k["toplam_kayit"] == 4 and "10.1.2.3" not in json.dumps(k) and "[ip]" in k["kategoriler"][0]["kategori"]  # IP serbest metinden silindi
        ac = araclar.calistir(b, "acik_kayitlar", {"musteri": kod, "tur": "alarm", "adet": 3})
        assert len(ac["en_eski_acik_kayitlar"]) == 3 and ac["en_eski_acik_kayitlar"][0]["yas_gun"] == pytest.approx(3, abs=0.2)
        assert ac["toplam_acik"] == {"alarm": 6}  # liste adet sinirli (3), toplam ailenin tum acik alarmlari
        assert araclar.calistir(b, "acik_kayitlar", {"musteri": kod})["toplam_acik"] == {"alarm": 6, "sikayet": 0, "talep": 0}  # tur verilmezse her tur


def test_ci_kirilimi_konumu_bos_kayitlar_farkli_ci_sayisina_girmez():
    _, _, alfa, _, _ = _veri()
    kayit_ekle(alfa, "alarm", gun_once=2, durum="open", adet=5, ci="")  # konum bilgisi olmayan alarmlar
    with oturum() as db:
        b = _baglam(db)
        kod = next(s["musteri"] for s in araclar.calistir(b, "musteri_listesi", {"sirala": "alarm"})["satirlar"] if s["skor"] == 88.0)
        ci = araclar.calistir(b, "ci_kirilimi", {"musteri": kod, "tur": "alarm", "adet": 5})
        assert ci["toplam_kayit"] == 13 and ci["farkli_ci"] == 2  # '—' grubu satirlarda gorunur ama CI sayilmaz
        assert any(x["ci"] == "—" and x["adet"] == 5 for x in ci["ci"])


def test_kayit_trendi_pencere_oncesi_acilip_simdi_kapananlar_kapanan_sayilir_acilan_sayilmaz():
    """Eski kayitlari temizlemek 'birikim' gibi gorunmesin: pencere ONCESI acilip pencere ICINDE kapanan kayit kapandigi doneme 'kapanan' yazilir, 'acilan'a girmez."""
    _, _, alfa, _, _ = _veri()
    kayit_ekle(alfa, "alarm", gun_once=400, durum="closed", kapanis_gun_once=5, adet=4)
    with oturum() as db:
        b = _baglam(db)
        kod = next(s["musteri"] for s in araclar.calistir(b, "musteri_listesi", {"sirala": "alarm"})["satirlar"] if s["skor"] == 88.0)
        t = araclar.calistir(b, "kayit_trendi", {"musteri": kod, "tur": "alarm", "periyot": "ay", "adet": 7})
    assert sum(x["acilan"] for x in t["donemler"]) == 8  # cati 6 + istirak 2; 400 gun once acilanlar pencere disinda (eski aylar da listelenmez)
    assert sum(x["kapanan"] for x in t["donemler"]) == 6  # istirak 2 + eski 4
    assert all(x["donem"] >= (datetime.now(UTC) - timedelta(days=60)).strftime("%Y-%m") for x in t["donemler"])  # yalniz yakin aylar


def test_gecersiz_girdi_hata_doner_dongu_dusmez():
    _veri()
    with oturum() as db:
        b = _baglam(db)
        kod = araclar.calistir(b, "musteri_listesi", {})["satirlar"][0]["musteri"]
        assert "tur:" in araclar.calistir(b, "kayit_trendi", {"musteri": kod, "tur": "yok"})["hata"]
        assert "hata" in araclar.calistir(b, "kayit_trendi", {"tur": "alarm"})  # musteri kodu yok
        assert araclar.calistir(b, "yok_arac", {})["hata"].startswith("'yok_arac'")
        assert araclar.calistir(b, "musteri_listesi", "bozuk girdi")["toplam_musteri"] == 2  # sozluk degilse bos girdi
        assert len(araclar.calistir(b, "musteri_listesi", {"adet": 10**6})["satirlar"]) <= 25  # adet tavanli


def test_cikti_boyut_siniri(monkeypatch):
    _veri()
    monkeypatch.setattr(araclar, "EN_COK_CIKTI_BAYT", 50)
    with oturum() as db:
        r = araclar.calistir(_baglam(db), "portfoy_ozeti", {})
    assert "çok büyük" in r["hata"]


def test_portfoy_ozeti_ve_erken_uyari_listesi():
    _veri()
    with oturum() as db:
        r = araclar.calistir(_baglam(db), "portfoy_ozeti", {})
        assert r["musteri"] == 2 and r["acik"]["alarm"] == 7 and r["segment"] == {"SA": 1, "MA": 1}
        assert araclar.calistir(_baglam(db), "erken_uyari_listesi", {})["satirlar"] is not None


# --- ajan dongusu ---------------------------------------------------------------------------------------------------------------------
class Senaryo:
    """Sahte model: onceden yazilmis yanit sirasi; gelen mesajlari saklar."""

    def __init__(self, *yanitlar):
        self.yanitlar = list(yanitlar)
        self.gelen: list[dict] = []

    def __call__(self, **k):
        self.gelen.append(json.loads(json.dumps(k, default=str)))
        return self.yanitlar.pop(0) if len(self.yanitlar) > 1 else self.yanitlar[0]


def _arac(ad, girdi, kimlik="a1", metin=""):
    icerik = ([{"type": "text", "text": metin}] if metin else []) + [{"type": "tool_use", "id": kimlik, "name": ad, "input": girdi}]
    return {"content": icerik, "stop_reason": "tool_use", "usage": {"input_tokens": 100, "output_tokens": 20}, "model": "sahte-model"}


def _son(metin):
    return {"content": [{"type": "text", "text": metin}], "stop_reason": "end_turn", "usage": {"input_tokens": 50, "output_tokens": 30}, "model": "sahte-model"}


def test_ajan_arac_cagirir_izi_tutar_yanitta_kodlari_gercek_adla_degistirir():
    _veri()
    sen = Senaryo(
        _arac("musteri_listesi", {"sirala": "alarm", "adet": 3}, metin="Önce portföye bakayım."),
        _son("## Özet\nMusteri-01 en çok alarm üreten müşteri."),
    )
    ilerleme = []
    with oturum() as db:
        r = ajan.calistir(db, ADMIN, "En riskli müşteri hangisi?", mesaj=sen, ilerleme=ilerleme.append)
    assert r["yanit"] == "## Özet\nAlfa Holding en çok alarm üreten müşteri."  # kod yerelde gercek adla geri kondu
    assert r["kullanim"] == {"girdi_token": 150, "cikti_token": 50, "tur": 2, "arac": 1} and r["model"] == "sahte-model" and r["mod"] == "takma"
    assert [i["tur"] for i in r["iz"]] == ["dusunce", "arac"] and r["iz"][1]["arac"] == "musteri_listesi" and r["iz"][1]["sonuc"] == "2 satır" and ilerleme == r["iz"]
    # ikinci turda model arac sonucunu aldi
    sonuc_mesaji = sen.gelen[1]["mesajlar"][-1]["content"][0]
    assert sonuc_mesaji["type"] == "tool_result" and sonuc_mesaji["tool_use_id"] == "a1" and sonuc_mesaji["is_error"] is False
    assert sen.gelen[0]["sistem"].startswith("Sen TAMLIFE") and len(sen.gelen[0]["araclar"]) == 10


def test_modele_gercek_ad_gitmez_takma_modda_soru_dahil():
    _veri()
    sen = Senaryo(_arac("musteri_listesi", {}), _arac("kategori_dagilimi", {"musteri": "Musteri-01", "tur": "sikayet"}, kimlik="a2"), _son("tamam"))
    with oturum() as db:
        ajan.calistir(db, ADMIN, "Alfa Holding ve Beta Gida Sanayi hakkında 10.2.3.4 adresli cihaz için bilgi ver", mesaj=sen)
    giden = json.dumps(sen.gelen, ensure_ascii=False)
    soru = sen.gelen[0]["mesajlar"][0]["content"]
    assert "Alfa" not in giden and "Beta Gida" not in giden and "nw_li" not in giden and "10.1.2.3" not in giden and "10.2.3.4" not in giden
    assert "Musteri-01" in soru and "Musteri-02" in soru and "[ip]" in soru  # sorudaki adlar kodlandi (sirket eki olmadan yazilan kisa ad dahil)


def test_sayi_modunda_soru_gider_ama_serbest_metin_gitmez():
    _veri()
    sen = Senaryo(_arac("kategori_dagilimi", {"musteri": "Musteri-01", "tur": "sikayet"}), _son("tamam"))
    with oturum() as db:
        ajan.calistir(db, ADMIN, "Alfa Holding şikayetlerini incele", mesaj=sen, mod="sayi")
        b = _baglam(db, mod="sayi")
        kod = araclar.calistir(b, "musteri_listesi", {})["satirlar"][0]["musteri"]
        k = araclar.calistir(b, "kategori_dagilimi", {"musteri": kod, "tur": "sikayet"})
    assert "Alfa" not in sen.gelen[0]["mesajlar"][0]["content"] and "Musteri-01" in sen.gelen[0]["mesajlar"][0]["content"]
    assert all(x["kategori"] == "" for x in k["kategoriler"])  # sayi modunda kategori metni gitmez, yalniz sayilar


def test_kisa_ad_eslesmesi_belirsizse_eklenmez():
    t = Takma()
    t.bilinenler([("Alfa Holding A.Ş.", "Musteri", 1), ("Alfa Gida A.Ş.", "Musteri", 2), ("Beta Sigorta Ltd. Şti.", "Musteri", 3), ("Beta Sigorta Anonim Şirketi", "Musteri", 4)])
    s = t.soru("alfa holding, alfa gida, beta sigorta")
    assert s.startswith("Musteri-01, Musteri-02") and "beta sigorta" in s  # "Beta Sigorta" iki farkli varligin kisa adi: kodlanmaz, tam unvan gerekir
    assert t.soru("Beta Sigorta Ltd. Şti. ile") == "Musteri-03 ile"


def test_arac_hatasi_modele_is_error_doner_dongu_surer():
    _veri()
    sen = Senaryo(_arac("musteri_detayi", {"musteri": "Musteri-99"}), _son("Müşteri bulunamadı, listeden alacağım."))
    with oturum() as db:
        r = ajan.calistir(db, ADMIN, "x", mesaj=sen)
    assert r["iz"][0]["hata"] is True and r["yanit"].startswith("Müşteri bulunamadı")
    assert sen.gelen[1]["mesajlar"][-1]["content"][0]["is_error"] is True


def test_sinira_ulasinca_aracsiz_son_rapor_istenir(monkeypatch):
    _veri()
    monkeypatch.setattr(ajan, "EN_COK_TUR", 2)
    sen = Senaryo(_arac("portfoy_ozeti", {}), _arac("portfoy_ozeti", {}, kimlik="a2"), _son("Eldeki verilerle rapor."))
    with oturum() as db:
        r = ajan.calistir(db, ADMIN, "x", mesaj=sen)
    assert r["durdu"] == "sinir" and r["yanit"] == "Eldeki verilerle rapor." and r["kullanim"]["tur"] == 3
    assert sen.gelen[-1].get("araclar") is None and "sınırına ulaşıldı" in json.dumps(sen.gelen[-1]["mesajlar"][-1], ensure_ascii=False)
    # son (aracsiz rapor) tur kalan butceyle kisitlanmaz (varsayilan tur suresi); onceki turlar butceyle sinirli (en az 30 sn)
    assert sen.gelen[-1]["zaman_asimi"] is None and all(g["zaman_asimi"] >= 30 for g in sen.gelen[:-1])


def test_arac_sayisi_sinirlidir(monkeypatch):
    _veri()
    monkeypatch.setattr(ajan, "EN_COK_ARAC", 1)
    sen = Senaryo(_arac("portfoy_ozeti", {}), _arac("portfoy_ozeti", {}, kimlik="a2"), _son("Bitti."))
    with oturum() as db:
        r = ajan.calistir(db, ADMIN, "x", mesaj=sen)
    assert r["kullanim"]["arac"] == 1 and r["durdu"] == "sinir"


def test_iptal_dongu_basinda_yukselir():
    _veri()
    with oturum() as db, pytest.raises(ajan.Iptal):
        ajan.calistir(db, ADMIN, "x", mesaj=Senaryo(_son("hic cagrilmaz")), iptal=lambda: True)


def test_kapsam_musterisi_gorunmuyorsa_404_gorunuyorsa_odak_verilir():
    _, _, alfa, beta, _ = _veri()
    pers = Principal(username="tam_a", role="TeamMember", is_admin=False)
    with oturum() as db:
        from app.musteri.servis import MusteriHata

        with pytest.raises(MusteriHata) as e:
            ajan.calistir(db, pers, "x", musteri_id=beta, mesaj=Senaryo(_son("x")))
        assert e.value.kod == 404  # baskasinin karti: varligi sizdirilmaz
        sen = Senaryo(_son("tamam"))
        ajan.calistir(db, pers, "x", musteri_id=alfa, mesaj=sen)
    assert "Kapsam:" in sen.gelen[0]["mesajlar"][0]["content"] and "Musteri-01" in sen.gelen[0]["mesajlar"][0]["content"] and "Alfa" not in sen.gelen[0]["mesajlar"][0]["content"]


def test_analiz_cati_istirak_secilince_cati_gorunuyorsa_cati_degilse_403_baskasinin_karti_404():
    _, b, alfa, _beta, istirak = _veri()
    enerji = musteri_ekle("Alfa Enerji", sahip=b, ust=alfa)  # cati Alfa tam_a'nin; bu istirak tam_b'nin
    tam_a, tam_b = (Principal(username=ad, role="TeamMember", is_admin=False) for ad in ("tam_a", "tam_b"))
    with oturum() as db:
        for kim in (tam_a, ADMIN):  # cati sahibi ve yonetici: istirak secilse de hedef cati (aile analizi)
            assert araclar.analiz_cati(db, kim, enerji).id == alfa and araclar.analiz_cati(db, kim, alfa).id == alfa
        with pytest.raises(UygulamaHatasi) as e:
            araclar.analiz_cati(db, tam_b, enerji)  # yalniz istirak tam_b'nin: cati kendisine gorunmez
        assert e.value.kod == 403
        with pytest.raises(UygulamaHatasi) as e2:
            araclar.analiz_cati(db, tam_b, istirak)  # Alfa Lojistik tam_a'nin: tam_b icin yok
        assert e2.value.kod == 404
        with pytest.raises(UygulamaHatasi) as e3:
            ajan.calistir(db, tam_b, "x", musteri_id=enerji, mesaj=Senaryo(_son("x")))  # ajan yolu da ayni kurala uyar
        assert e3.value.kod == 403

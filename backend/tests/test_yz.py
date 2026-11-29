# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""TAM analiz ajani (app.yz): takma ad, saglayici, salt okunur araclar ve arac cagirma dongusu (2026-11-29). Gercek model cagrilmaz."""

from __future__ import annotations

import json
import urllib.error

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
    assert t.coz("Musteri-01 için TAM-01 ve CI-01 incelendi") == "Alfa Holding A.Ş. için Ali Veli ve CI-01 incelendi"  # adi bilinmeyen kod oldugu gibi kalir
    assert Takma("gercek").coz("Musteri-01") == "Musteri-01"  # yalniz takma modda cozulur


# --- saglayici ------------------------------------------------------------------------------------------------------------------------
@pytest.fixture()
def ortam(monkeypatch):
    for ad in ("TAMLIFE_YZ_VERI_PAYLASIMI", "TAMLIFE_YZ_SAKA_ADRES", "TAMLIFE_YZ_SAKA_ANAHTAR", "TAMLIFE_YZ_SAKA_CA", "TAMLIFE_YZ_AJAN_MODEL", "TAMLIFE_YZ_VERI_MODU"):
        monkeypatch.delenv(ad, raising=False)
    return monkeypatch


def _hazir(ortam):
    ortam.setenv("TAMLIFE_YZ_VERI_PAYLASIMI", "izinli")
    ortam.setenv("TAMLIFE_YZ_SAKA_ADRES", "https://saka.ornek/")
    ortam.setenv("TAMLIFE_YZ_SAKA_ANAHTAR", "gizli-anahtar-123")


def test_durum_eksikleri_listeler_anahtari_gostermez(ortam):
    d = saglayici.durum()
    assert d["hazir"] is False and d["model"] is None and set(d["eksik"]) == {"TAMLIFE_YZ_VERI_PAYLASIMI=izinli", "TAMLIFE_YZ_SAKA_ADRES", "TAMLIFE_YZ_SAKA_ANAHTAR"}
    _hazir(ortam)
    d = saglayici.durum()
    assert d == {"hazir": True, "model": saglayici.VARSAYILAN_MODEL, "mod": "takma", "eksik": []} and "gizli" not in json.dumps(d)
    ortam.setenv("TAMLIFE_YZ_VERI_MODU", "gercek")
    ortam.setenv("TAMLIFE_YZ_AJAN_MODEL", "claude-sonnet-5-5")
    assert saglayici.durum()["mod"] == "gercek" and saglayici.durum()["model"] == "claude-sonnet-5-5"
    ortam.setenv("TAMLIFE_YZ_VERI_MODU", "bilinmeyen")
    assert saglayici.veri_modu() == "takma"  # gecersiz mod: guvenli varsayilan


def test_mesaj_hazir_degilse_503(ortam):
    with pytest.raises(UygulamaHatasi) as e:
        saglayici.mesaj(mesajlar=[{"role": "user", "content": "x"}])
    assert e.value.kod == 503


def test_mesaj_istegi_dogru_kurar_ve_yaniti_doner(ortam):
    _hazir(ortam)
    gelen = {}

    def sahte(adres, basliklar, govde, zaman_asimi):
        gelen.update(adres=adres, basliklar=basliklar, govde=json.loads(govde), zaman_asimi=zaman_asimi)
        return {"content": [{"type": "text", "text": "tamam"}], "usage": {"input_tokens": 3, "output_tokens": 1}}

    ortam.setattr(saglayici, "_gonder", sahte)
    r = saglayici.mesaj(mesajlar=[{"role": "user", "content": "merhaba"}], sistem="sen bir ajansin", araclar=[{"name": "a"}], max_tokens=50, zaman_asimi=9)
    assert r["content"][0]["text"] == "tamam" and gelen["adres"] == "https://saka.ornek/v1/messages" and gelen["zaman_asimi"] == 9
    assert gelen["govde"]["system"] == "sen bir ajansin" and gelen["govde"]["tools"] == [{"name": "a"}] and gelen["govde"]["max_tokens"] == 50
    assert gelen["basliklar"]["x-api-key"] == "gizli-anahtar-123" and gelen["basliklar"]["anthropic-version"] == saglayici.ANTHROPIC_SURUM


def test_gecici_hatada_yeniden_dener_kalici_hatada_dusurur_anahtari_sizdirmaz(ortam):
    _hazir(ortam)
    ortam.setattr(saglayici.time, "sleep", lambda s: None)
    cagri = []

    def gecici(*a):
        cagri.append(1)
        if len(cagri) < 3:
            raise urllib.error.HTTPError("u", 503, "kapali", None, None)  # type: ignore[arg-type]
        return {"content": []}

    ortam.setattr(saglayici, "_gonder", gecici)
    assert saglayici.mesaj(mesajlar=[{"role": "user", "content": "x"}]) == {"content": []} and len(cagri) == 3

    def kalici(*a):
        raise urllib.error.HTTPError("https://saka.ornek/v1/messages?key=gizli-anahtar-123", 401, "yetkisiz", None, None)  # type: ignore[arg-type]

    ortam.setattr(saglayici, "_gonder", kalici)
    with pytest.raises(UygulamaHatasi) as e:
        saglayici.mesaj(mesajlar=[{"role": "user", "content": "x"}])
    assert e.value.kod == 502 and "gizli" not in e.value.mesaj and "saka.ornek" not in e.value.mesaj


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

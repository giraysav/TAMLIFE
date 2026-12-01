# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""Kural tabanli analiz (app.yz.bulgu), hizli mod yardimcilari (hizli.py) ve yerel uygulama yoneticisi (yerel_sunucu.py), 2026-11-29. Gercek model ve uygulama yok."""

from __future__ import annotations

import sys
import time
from datetime import date
from typing import ClassVar

import pytest
from conftest import kayit_ekle, musteri_ekle
from test_yz import _baglam, _veri

from app.db import oturum
from app.models import Customer
from app.ortak import UygulamaHatasi
from app.session import Principal
from app.yz import bulgu, hizli, yerel_sunucu

BUGUN = date(2026, 11, 29)


def _donemler(adetler, kapanma=None, mesai=0.2, kismi=3, kapanan=None):
    """2026-10'a biten tam aylar + icinde bulunulan (tamamlanmamis) 2026-11."""
    aylar = [f"2026-{m:02d}" for m in range(11 - len(adetler), 11)]
    s = [
        {"donem": a, "acilan": n, "kapanan": n if kapanan is None else kapanan, "mesai_disi_oran": mesai, "ort_kapanma_saat": kapanma[i] if kapanma else 10.0}
        for i, (a, n) in enumerate(zip(aylar, adetler, strict=True))
    ]  # fmt: skip
    s.append({"donem": "2026-11", "acilan": kismi, "kapanan": 0, "mesai_disi_oran": mesai, "ort_kapanma_saat": None})
    return s


def _basliklar(liste):
    return [x.baslik for x in liste]


# --- kurallar (saf: arac ciktisi -> bulgu) -----------------------------------------------------------------------------------------------
def test_trend_artisi_tamamlanmamis_ayi_saymaz_ve_kucuk_sayida_aramaz():
    b = bulgu.trend_kurali("alarm", _donemler([10, 10, 10, 10, 40]), BUGUN)
    assert _basliklar(b) == ["Alarm sayısında artış"] and b[0].seviye == "yuksek" and "2026-10" in b[0].kanit and "×4" in b[0].kanit and b[0].kaynak == "kayit_trendi"
    assert bulgu.trend_kurali("alarm", _donemler([10, 10, 10, 10, 10], kismi=90), BUGUN) == []  # icinde bulunulan ay kismi: trend yaniltmaz
    assert bulgu.trend_kurali("alarm", _donemler([1, 1, 1, 1, 4]), BUGUN) == []  # kucuk sayida oran yaniltir (alarm icin en az 20)
    orta = bulgu.trend_kurali("sikayet", _donemler([4, 4, 4, 4, 7], mesai=0.1), BUGUN)
    assert orta and orta[0].seviye == "orta"  # x1,75: ivme var ama 2 kat degil


def test_trend_bosluklu_aylar_sifirla_doldurulur_bayat_ay_bulgu_uretmez_sifir_tabanli_sicrama_yakalanir():
    """2026-12-01 gercek veri taramasi: arac yalniz kaydi olan aylari doner."""

    def ay(donem, n):
        return {"donem": donem, "acilan": n, "kapanan": n, "mesai_disi_oran": 0.1, "ort_kapanma_saat": 5.0}

    # bayat: son kayitli ay Eylul (Ekim'de hic kayit yok) -> Eylul'u "son tam donem" saymak 2 ay onceki durumu guncelmis gibi gosterirdi
    assert bulgu.trend_kurali("alarm", [ay("2026-06", 10), ay("2026-07", 10), ay("2026-08", 10), ay("2026-09", 60)], BUGUN) == []
    # bosluk: Eylul kaydi yok = 0; onceki 4 ay (Haz..Eyl) ortalamasi (10+10+10+0)/4 = 7,5 (bosluk atlansaydi 10 cikardi)
    b = bulgu.trend_kurali("alarm", [ay("2026-06", 10), ay("2026-07", 10), ay("2026-08", 10), ay("2026-10", 30)], BUGUN)
    assert _basliklar(b) == ["Alarm sayısında artış"] and "ortalaması 7,5" in b[0].kanit and "×4" in b[0].kanit
    # sifir tabanli sicrama: onceki aylarda hic kayit yok, son ay 40 -> yakalanir (oran tanimsiz: yalniz 'orta')
    s = bulgu.trend_kurali("alarm", [ay("2026-10", 40)], BUGUN)
    assert _basliklar(s) == ["Alarm sayısında artış"] and s[0].seviye == "orta" and "hiç kayıt yoktu" in s[0].kanit
    assert bulgu.trend_kurali("alarm", [ay("2026-10", 15)], BUGUN) == []  # alarm icin en az 20
    assert bulgu.trend_kurali("alarm", [], BUGUN) == []
    # ocak: onceki ay aralik, trend penceresi yil sinirini asar
    assert bulgu.trend_kurali("alarm", [ay("2026-12", 40)], date(2027, 1, 20))[0].kanit.startswith("2026-12 döneminde 40 alarm")


def test_kapanma_suresi_birikim_ve_mesai_disi_kurallari():
    uzun = bulgu.trend_kurali("talep", _donemler([5, 5, 5, 5, 5], kapanma=[10, 10, 10, 10, 60], mesai=0.1), BUGUN)
    assert _basliklar(uzun) == ["Talep kapanma süresi uzuyor"] and "60" in uzun[0].kanit and "×6" in uzun[0].kanit
    hizli_kapanan = bulgu.trend_kurali("talep", _donemler([5, 5, 5, 5, 5], kapanma=[10, 10, 10, 10, 15], mesai=0.1), BUGUN)
    assert hizli_kapanan == []  # 24 saat tabani ve 1,5 kat esigi altinda
    assert bulgu.trend_kurali("talep", _donemler([5, 5, 5, 5, 2], kapanma=[10, 10, 10, 10, 60], mesai=0.1), BUGUN) == []  # son ayda 2 kayit: ornek yetersiz
    assert bulgu.trend_kurali("talep", _donemler([5, 5, 5, 5, 5], kapanma=[0.4, 0.4, 0.4, 0.4, 175], mesai=0.1), BUGUN) == []  # taban 1 saatin altinda: x439 gibi anlamsiz oran uretilmez
    birikim = bulgu.trend_kurali("sikayet", _donemler([10, 10, 10, 10, 10], kapanan=2, mesai=0.1), BUGUN)
    assert "Şikayet birikimi" in _basliklar(birikim) and "30 şikayet açıldı, 6 kapandı" in birikim[0].kanit
    gece = bulgu.trend_kurali("sikayet", _donemler([5, 5, 5, 5, 5, 5], mesai=0.6), BUGUN)
    assert _basliklar(gece) == ["Şikayet kayıtlarının çoğu mesai dışı"] and gece[0].seviye == "dusuk"
    assert bulgu.trend_kurali("alarm", _donemler([5, 5, 5, 5, 5, 5], mesai=0.6), BUGUN) == []  # alarmlar dogasi geregi gece de gelir: alarm esigi %65


def test_ci_kurali_tek_ci_yogunlasmasi_ve_kucuk_orneklem():
    ci = {"toplam_kayit": 20, "farkli_ci": 3, "ci": [{"ci": "CI-01", "adet": 18, "pay": 0.9, "ort_kapanma_saat": 12.5}, {"ci": "CI-02", "adet": 1, "pay": 0.05}, {"ci": "CI-03", "adet": 1, "pay": 0.05}]}
    b = bulgu.ci_kurali(ci)
    assert _basliklar(b) == ["Tek CI'da yoğunlaşma (tekrarlayan arıza)"] and b[0].seviye == "yuksek" and "%90" in b[0].kanit and "CI-01" in b[0].eylem and "12,5 saat" in b[0].kanit
    assert bulgu.ci_kurali({**ci, "toplam_kayit": 9}) == []  # 10'dan az kayitta pay yaniltir
    orta = bulgu.ci_kurali({"toplam_kayit": 30, "farkli_ci": 6, "ci": [{"ci": "CI-01", "adet": 10, "pay": 0.33}, {"ci": "CI-02", "adet": 8, "pay": 0.27}, {"ci": "CI-03", "adet": 7, "pay": 0.25}]})
    assert _basliklar(orta) == ["Kayıtlar birkaç CI'da toplanıyor"]
    assert bulgu.ci_kurali({"toplam_kayit": 0, "ci": []}) == []
    # 'yogunlasma' karsilastirma ister: 1-2 CI'li musteride tek CI'nin payi zaten >= %50 (tek devrenin alarmlari ondan gelir) -> bulgu yok
    assert bulgu.ci_kurali({**ci, "farkli_ci": 2, "ci": ci["ci"][:2]}) == [] and bulgu.ci_kurali({**ci, "farkli_ci": 1, "ci": ci["ci"][:1]}) == []
    # konumu bos kayitlar ('—') CI sayilmaz: en kalabalik grup '—' olsa da CI yogunlasmasi gibi raporlanmaz
    bos = {"toplam_kayit": 40, "farkli_ci": 3, "ci": [{"ci": "—", "adet": 30, "pay": 0.75}, {"ci": "CI-01", "adet": 5, "pay": 0.125}, {"ci": "CI-02", "adet": 3, "pay": 0.075}, {"ci": "CI-03", "adet": 2, "pay": 0.05}]}
    assert bulgu.ci_kurali(bos) == []
    assert "kadarı tek CI'dan geliyor" in b[0].kanit and "3 farklı CI içinde" in b[0].kanit  # %90'i degil: sayiya gore ek (ı/i/ü/u) degisir, 'kadarı' sabit


def test_kategori_kurali_tek_kategori_bilgi_tasimaz():
    tek = {"toplam_kayit": 9753, "kategoriler": [{"kategori": "AVAILABILITY", "adet": 9753, "pay": 1.0}]}
    assert bulgu.kategori_kurali(tek, "alarm") == []  # alarmlarin hepsi ayni kategori: baskinlik degil
    iki = {"toplam_kayit": 100, "kategoriler": [{"kategori": "VPN", "adet": 63, "pay": 0.63}, {"kategori": "Ses", "adet": 37, "pay": 0.37}]}
    b = bulgu.kategori_kurali(iki, "sikayet")
    assert _basliklar(b) == ["Baskın şikayet kategorisi"] and "%63" in b[0].kanit and '"VPN"' in b[0].kanit
    assert bulgu.kategori_kurali({**iki, "toplam_kayit": 5}, "sikayet") == []


def test_acik_kayit_kurali_gercek_yas_dagilimina_gore_esikler_talep_ve_alarm_yuksek_olmaz():
    """2026-12-01 gercek yas dagilimi (musteri ailesi basina en eski acik kayit): sikayet ortanca 3,7 gun; talep ortanca 32 gun, %33'u >= 180 gun; alarm ortanca 129 gun."""

    def acik(sayac=None, **turler):
        """acik_kayitlar araci ciktisi: en eski kayitlar + ailenin turlere gore TOPLAM acik sayisi (sayac verilmezse toplam yok)."""
        return {t: {"toplam_acik": {t: sayac[t]} if sayac and t in sayac else {}, "en_eski_acik_kayitlar": [{"tur": t, "yas_gun": y, "kategori": "X", "ci": "CI-01"} for y in yaslar]} for t, yaslar in turler.items()}

    sayac = {"alarm": 581, "sikayet": 13, "talep": 0}
    y = bulgu.acik_kurali(acik(sayac, sikayet=(20, 3)))
    assert _basliklar(y) == ["Uzun süredir açık şikayet kayıtları"] and y[0].seviye == "yuksek" and "20 gündür" in y[0].kanit
    assert "incelenen en eski 2 açık şikayet kaydından 1 tanesi 7 günden eski" in y[0].kanit and "Toplam açık şikayet: 13." in y[0].kanit  # liste sinirli: toplam ayri verilir
    assert bulgu.acik_kurali(acik(sikayet=(9,)))[0].seviye == "orta" and bulgu.acik_kurali(acik(sayac, sikayet=(3, 6))) == [] and bulgu.acik_kurali({}) == []
    # talep: haftalar surer, eskiler yaygin -> 14 gun dusuk, 60 gun orta, ASLA yuksek (14 gunde 43 musteri yuksek cikiyordu)
    assert bulgu.acik_kurali(acik(talep=(9,))) == [] and bulgu.acik_kurali(acik(talep=(20,)))[0].seviye == "dusuk"
    t = bulgu.acik_kurali(acik({"talep": 1}, talep=(272,)))
    assert t[0].seviye == "orta" and "Toplam açık talep: 1." in t[0].kanit
    # alarm: yas degil BIRIKIMIN BUYUKLUGU (alarmlar neredeyse hic kapanmaz; ortanca en eski yas 129 gun)
    a = bulgu.acik_kurali(acik(sayac, alarm=(240, 100)))
    assert _basliklar(a) == ["Çok sayıda kapanmamış alarm"] and a[0].seviye == "orta" and "581 açık alarm var" in a[0].kanit and "kapatın" in a[0].eylem
    assert bulgu.acik_kurali(acik({"alarm": 1}, alarm=(129,))) == []  # tek eski alarm: gurultu (gercek veride musteri 9)
    assert bulgu.acik_kurali(acik({"alarm": 12}, alarm=(129,)))[0].seviye == "dusuk"
    assert bulgu.acik_kurali(acik({"alarm": 99}, alarm=(129,)))[0].seviye == "dusuk" and bulgu.acik_kurali(acik({"alarm": 100}, alarm=(129,)))[0].seviye == "orta"
    assert bulgu.acik_kurali(acik({"alarm": 500}, alarm=(20,))) == []  # 30 gunden genc birikim alarm hijyeni degil
    karma = bulgu.acik_kurali(acik(sayac, sikayet=(15,), talep=(70,), alarm=(300,)))  # her tur ayri bulgu; alarmlar sikayet / talebi gizlemez
    assert [(b.baslik, b.seviye) for b in karma] == [("Uzun süredir açık şikayet kayıtları", "yuksek"), ("Uzun süredir açık talep kayıtları", "orta"), ("Çok sayıda kapanmamış alarm", "orta")]
    assert all(b.seviye != "yuksek" for b in bulgu.acik_kurali(acik({"alarm": 5000, "talep": 50}, talep=(400,), alarm=(400,))))  # talep ve alarm hicbir kosulda yuksek degil


def test_devre_kurali_erisilebilirlik_ve_paket_kaybi_oran_olarak():
    def dev(e, k=0.0):
        return {"olcumler": [{"ci": "CI-01", "donem": "2026-11", "erisilebilirlik": e, "paket_kaybi": k, "gecikme_ms": 5}]}

    assert bulgu.devre_kurali(dev(0.9930))[0].seviye == "yuksek" and "%99,3" in bulgu.devre_kurali(dev(0.9930))[0].kanit  # panelin erken uyari esigi (%99,5) altinda
    assert bulgu.devre_kurali(dev(0.9985))[0].seviye == "orta"
    assert bulgu.devre_kurali(dev(0.99995, 6.5e-5)) == []  # gercek verideki tipik degerler
    assert _basliklar(bulgu.devre_kurali(dev(1.0, 0.02))) == ["Devrede paket kaybı yüksek"]
    assert bulgu.devre_kurali({"olcumler": []}) == []


def test_devre_kurali_tum_devreleri_tarar_ayni_devreyi_tekrarlamaz_kismi_ayi_ve_tutarsiz_olcumu_ayirir():
    def o(ci, donem, e, k=0.0, saat=600):
        return {"ci": ci, "donem": donem, "erisilebilirlik": e, "paket_kaybi": k, "olcum_saati": saat}

    # 3. devre kotu: eski surum yalniz ilk 4 olcume bakip kacirirdi (gercek veride her devre 2 aylik satir verir -> yalniz ilk 2 devre okunurdu)
    satirlar = [o("CI-01", "2026-12", None, None, 0), o("CI-01", "2026-11", 0.99999), o("CI-02", "2026-12", None, None, 0), o("CI-02", "2026-11", 0.99999), o("CI-03", "2026-12", None, None, 0), o("CI-03", "2026-11", 0.98)]
    b = bulgu.devre_kurali({"olcumler": satirlar})
    assert _basliklar(b) == ["Devre erişilebilirliği hedefin altında"] and "CI-03" in b[0].kanit and "%98" in b[0].kanit
    # ayni devre iki ay ust uste sayilmaz: yalniz en guncel donem
    iki_ay = bulgu.devre_kurali({"olcumler": [o("CI-01", "2026-12", 0.98), o("CI-01", "2026-11", 0.97)]})
    assert len(iki_ay) == 1 and "2026-12" in iki_ay[0].kanit
    # ayin ilk gunleri: olcum saati yetersiz donem atlanir, bir onceki ay degerlendirilir
    kismi = bulgu.devre_kurali({"olcumler": [o("CI-01", "2026-12", 0.90, 0.0, 5), o("CI-01", "2026-11", 0.9999)]})
    assert kismi == []
    # erisilebilirlik %0 ama paket kaybi dusuk: tam kesinti ile celisir -> 'yuksek kesinti' degil 'olcum tutarsiz' (gercek veride CI %0 / kayip %4 / 395 saat)
    t = bulgu.devre_kurali({"olcumler": [o("CI-02", "2026-11", 0.0, 0.04, 395)]})
    assert _basliklar(t) == ["Devre ölçümü tutarsız"] and t[0].seviye == "orta" and "%4" in t[0].kanit
    # TUM bulgular doner (sessizce kesilmez): siddete gore, esit siddette en dusuk erisilebilirlik once; gosterilecek sayiyi musteri_analizi sinirlar ve kesileni bildirir
    cok = bulgu.devre_kurali({"olcumler": [o("A", "2026-11", 0.998), o("B", "2026-11", 0.98), o("C", "2026-11", 0.9985), o("D", "2026-11", 0.97)]})
    assert [x.kanit.split(" ")[0] for x in cok] == ["D", "B", "A", "C"] and [x.seviye for x in cok] == ["yuksek", "yuksek", "orta", "orta"]


def test_detay_kurali_erken_uyari_ve_onceki_ay_raporu():
    uyari = {"seviye": "kritik", "puan": 75, "nedenler": ["Son 14 günde 34 yeni şikayet", "Tekrarlayan alarm"]}
    d = {"erken_uyari": uyari, "rapor_muaf": False, "son_raporlar": [{"donem": "2026-09", "gonderildi": True}]}
    b = bulgu.detay_kurali(d, BUGUN)
    assert _basliklar(b) == ["Erken uyarı seviyesi kritik (puan 75)", "Aylık rapor gönderilmemiş"] and b[0].seviye == "yuksek" and "34 yeni şikayet" in b[0].kanit
    assert "2026-10" in b[1].kanit  # kasim'in 29'unda beklenen: onceki ay (ekim)
    gonderildi = {**d, "son_raporlar": [{"donem": "2026-10", "gonderildi": True}], "erken_uyari": {"seviye": "izle", "puan": 20, "nedenler": []}}
    assert bulgu.detay_kurali(gonderildi, BUGUN) == []
    assert bulgu.detay_kurali({**d, "rapor_muaf": True, "erken_uyari": {}}, BUGUN) == []  # raporu muaf musteri icin rapor bulgusu yok
    ocak = bulgu.detay_kurali({**d, "son_raporlar": [], "erken_uyari": {}}, date(2027, 1, 15))
    assert "2026-12" in ocak[0].kanit  # ocak'ta onceki ay: bir onceki yilin aralik'i
    assert bulgu.detay_kurali({"erken_uyari": {"seviye": "yuksek", "puan": 40, "nedenler": []}, "rapor_muaf": True}, BUGUN)[0].baslik == "Erken uyarı seviyesi yüksek (puan 40)"  # ASCII 'yuksek' degil


def test_aylik_rapor_kurali_ay_basinda_iki_ay_oncesini_bekler_satir_sirasindan_bagimsiz():
    """Gercek veri: 1 Aralik'ta 'onceki ayin raporu gonderilmemis' 193 musterinin 153'une cikti; oysa rapor ayin ilk gunlerinde hazirlanir (2026-10 donemi 2-13 Kasim)."""

    def rapor(*donem_gonderildi):
        return {"erken_uyari": {}, "rapor_muaf": False, "son_raporlar": [{"donem": p, "gonderildi": g} for p, g in donem_gonderildi]}

    assert bulgu._beklenen_rapor_donemi(date(2026, 12, 1)) == "2026-10" and bulgu._beklenen_rapor_donemi(date(2026, 12, 12)) == "2026-10"
    assert bulgu._beklenen_rapor_donemi(date(2026, 12, 13)) == "2026-11" and bulgu._beklenen_rapor_donemi(date(2027, 1, 5)) == "2026-11" and bulgu._beklenen_rapor_donemi(date(2027, 2, 20)) == "2027-01"
    assert bulgu.detay_kurali(rapor(("2026-10", True)), date(2026, 12, 1)) == []  # 1 Aralik: Ekim gonderilmis, Kasim'in zamani gelmemis -> bulgu YOK
    assert bulgu.detay_kurali(rapor(("2026-10", True)), date(2026, 12, 20))[0].kanit.startswith("2026-11")  # 20 Aralik: Kasim raporu gecikmis
    assert bulgu.detay_kurali(rapor(("2026-09", True)), date(2026, 12, 1))[0].kanit.startswith("2026-10")  # Ekim eksik
    assert bulgu.detay_kurali(rapor(("2026-11", True)), date(2026, 12, 1)) == []  # daha yeni donem gonderilmis: beklenen donem de tamam sayilir
    # cok birimli aile: ayni donemde bir birim gonderilmis, biri degil -> satir SIRASI sonucu degistirmemeli
    assert bulgu.detay_kurali(rapor(("2026-10", False), ("2026-10", True)), date(2026, 12, 1)) == []
    assert bulgu.detay_kurali(rapor(("2026-10", True), ("2026-10", False)), date(2026, 12, 1)) == []
    assert bulgu.detay_kurali(rapor(("2026-10", False)), date(2026, 12, 1))[0].baslik == "Aylık rapor gönderilmemiş"
    assert bulgu.detay_kurali({"erken_uyari": {}, "rapor_muaf": False}, date(2026, 12, 1))[0].baslik == "Aylık rapor gönderilmemiş"  # hic rapor yok


def test_portfoy_kurali_en_riskli_ve_alarm_siralamasi():
    ozet = {"musteri": 191, "en_riskli": [{"musteri": "Musteri-03", "puan": 70, "seviye": "kritik"}]}
    liste = {"satirlar": [{"musteri": "Musteri-09", "acik": {"alarm": 581}}, {"musteri": "Musteri-03", "acik": {"alarm": 300}}]}
    b = bulgu.portfoy_kurali("Musteri-03", ozet, liste)
    assert _basliklar(b) == ["Portföyün en riskli müşterilerinden", "Açık alarm sayısında portföyün ilk 5'inde"] and "2. sırada" in b[1].kanit
    assert bulgu.portfoy_kurali("Musteri-77", ozet, liste) == []
    az = {"satirlar": [{"musteri": "Musteri-08", "acik": {"alarm": 2}}, {"musteri": "Musteri-03", "acik": {"alarm": 0}}]}
    assert bulgu.portfoy_kurali("Musteri-03", {"musteri": 25, "en_riskli": []}, az) == []  # 0 acik alarmla "portfoyde 2. sirada" demek anlamsiz (gercek veride cikti)
    # kucuk portfoyde herkes ilk 5'tedir: hicbir 'ilk 5' bulgusu uretilmez
    assert bulgu.portfoy_kurali("Musteri-03", {**ozet, "musteri": bulgu.PORTFOY_EN_AZ - 1}, liste) == [] and len(bulgu.portfoy_kurali("Musteri-03", {**ozet, "musteri": bulgu.PORTFOY_EN_AZ}, liste)) == 2
    # erken uyari seviyesi 'normal' (puan 1-14) en riskli sayilmaz; 'izleme' dusuk, 'yuksek' orta; seviye okunur adla yazilir (yuksek degil yüksek)
    def riskli(puan, seviye):
        return {"musteri": 191, "en_riskli": [{"musteri": "Musteri-03", "puan": puan, "seviye": seviye}]}

    assert bulgu.portfoy_kurali("Musteri-03", riskli(3, "normal"), {"satirlar": []}) == []
    izle = bulgu.portfoy_kurali("Musteri-03", riskli(20, "izle"), {"satirlar": []})
    assert [(x.seviye, "(izleme)" in x.kanit) for x in izle] == [("dusuk", True)]
    yuksek = bulgu.portfoy_kurali("Musteri-03", riskli(40, "yuksek"), {"satirlar": []})
    assert [(x.seviye, "(yüksek)" in x.kanit) for x in yuksek] == [("orta", True)]


def _arac_taklidi(monkeypatch, cevaplar):
    """bulgu'nun cagirdigi araclari sahteler: cevaplar {arac_adi: dict | callable(girdi)}; tanimsiz arac {'hata': ...}."""

    def sahte(b, ad, girdi):
        c = cevaplar.get(ad, {"hata": "tanimsiz"})
        return c(girdi) if callable(c) else c

    monkeypatch.setattr(bulgu.araclar, "calistir", sahte)


class _SahteBaglam:
    bugun = date(2026, 12, 1)

    def musteri_kodu(self, c):
        return "Musteri-01"


def test_arac_hatasi_normal_gibi_gosterilmez_eksik_veriye_yazilir(monkeypatch):
    """Gercek tarama: araclar hata verince rapor 'bulgu yok, normal sinirlar icinde' diyordu ve eksik listesi bos kaliyordu (sahte guvence)."""
    detay = {"musteri": "Musteri-01", "segment": "SA", "sektor": "Finans", "skor": 88.0, "skor_kriterleri": [], "acik": {"alarm": 0, "sikayet": 0, "talep": 0}, "erken_uyari": {}, "rapor_muaf": True, "son_raporlar": []}
    _arac_taklidi(monkeypatch, {"musteri_detayi": detay, "portfoy_ozeti": {"musteri": 10, "en_riskli": []}, "musteri_listesi": {"satirlar": []}, "devre_performansi": {"olcumler": []}})
    s = bulgu.musteri_analizi(_SahteBaglam(), type("C", (), {})())  # kayit_trendi, ci_kirilimi, kategori_dagilimi, acik_kayitlar: hata
    assert not s.bulgular and not s.yapilamadi
    assert any("Kayıt trendi" in e and "CI kırılımı" in e and "Açık kayıtlar" in e for e in s.eksik)
    assert "normal sınırlar içinde" not in s.ozet_satiri and "alınamadığı için" in s.ozet_satiri
    r = bulgu.rapor_metni(s)
    assert "Şu veriler alınamadı" in r and "yeniden çalıştırın" in r and "Mevcut izleme düzenini sürdürün" not in r  # bulgu yok ama eksik acikca yazili; 'surdurun' denmez
    tam = {**{k: {"donemler": [], "ci": [], "toplam_kayit": 0, "kategoriler": [], "en_eski_acik_kayitlar": []} for k in ("kayit_trendi", "ci_kirilimi", "kategori_dagilimi", "acik_kayitlar")}, "musteri_detayi": detay, "portfoy_ozeti": {"musteri": 10, "en_riskli": []}, "musteri_listesi": {"satirlar": []}, "devre_performansi": {"olcumler": []}}
    _arac_taklidi(monkeypatch, tam)
    temiz = bulgu.musteri_analizi(_SahteBaglam(), type("C", (), {})())
    assert "normal sınırlar içinde" in temiz.ozet_satiri and not any("alınamadı" in e for e in temiz.eksik)  # hata yoksa eski cumle
    assert "Mevcut izleme düzenini sürdürün" in bulgu.rapor_metni(temiz)


def test_musteri_detayi_alinamazsa_analiz_yapilamadi_der_normal_demez(monkeypatch):
    _arac_taklidi(monkeypatch, {})  # her arac hata
    s = bulgu.musteri_analizi(_SahteBaglam(), type("C", (), {})())
    assert s.yapilamadi and "analiz yapılamadı" in s.ozet_satiri
    r = bulgu.rapor_metni(s)
    assert "Analiz yapılamadı." in r and "Mevcut izleme düzenini sürdürün" not in r and "Eşiği aşan bulgu yok" not in r and "Müşteri detayı alınamadı" in r
    assert bulgu._dagilim([]) == "bulgu yok" and "( öncelik)" not in bulgu._dagilim([])


def test_portfoy_analizi_personel_yuku_ve_eksik_listeler(monkeypatch):
    class B:
        bugun = date(2026, 12, 1)

    ozet = {"musteri": 11, "erken_uyari": {"kritik": 2, "yuksek": 1}, "acik": {"alarm": 3}, "en_riskli": []}
    # personel gorunumu: tek satir -> "dengesiz" degil "kapasitenin ustunde"; erken uyari listesi hata verirse kanit bos kalmaz + eksik yazilir
    _arac_taklidi(monkeypatch, {"portfoy_ozeti": ozet, "musteri_listesi": {"satirlar": []}, "ekip_yuku": {"ekip": None, "tamlar": [{"tam": "TAM-01", "doluluk": 1.3}]}})
    s = bulgu.portfoy_analizi(B())
    basliklar = _basliklar(s.bulgular)
    assert "İş yükü kapasitenin üzerinde" in basliklar and "Ekip yükü dengesiz" not in basliklar
    erken = next(x for x in s.bulgular if "erken uyarılı" in x.baslik)
    assert erken.kanit == "Ayrıntı listesi alınamadı." and any("Erken uyarı listesi" in e for e in s.eksik)  # 'En yuksek puanlilar: .' bos cumle yok
    assert "Bazı veriler alınamadı" in s.ozet_satiri
    # yonetici gorunumu: iki TAM, belirgin fark -> dengesiz
    _arac_taklidi(monkeypatch, {"portfoy_ozeti": {**ozet, "erken_uyari": {}}, "erken_uyari_listesi": {"satirlar": []}, "musteri_listesi": {"satirlar": []},
                                "ekip_yuku": {"ekip": {"tam": 2}, "tamlar": [{"tam": "TAM-01", "doluluk": 1.3}, {"tam": "TAM-02", "doluluk": 0.5}]}})
    y = bulgu.portfoy_analizi(B())
    assert _basliklar(y.bulgular) == ["Ekip yükü dengesiz"] and "TAM-01" in y.bulgular[0].kanit and "TAM-02" in y.bulgular[0].kanit
    # hicbir bulgu yok: "0 bulgu ( oncelik)" degil duz cumle
    _arac_taklidi(monkeypatch, {"portfoy_ozeti": {"musteri": 12, "erken_uyari": {}, "acik": {"alarm": 0}, "en_riskli": []}, "erken_uyari_listesi": {"satirlar": []}, "musteri_listesi": {"satirlar": []}, "ekip_yuku": {"ekip": {"tam": 1}, "tamlar": []}})
    z = bulgu.portfoy_analizi(B())
    assert z.ozet_satiri == "12 müşteri; eşiği aşan portföy bulgusu yok." and not z.bulgular


def test_portfoy_analizi_ilk_5_toplanmasi_kucuk_portfoyde_aranmaz_seviye_okunur_adla_yazilir(monkeypatch):
    class B:
        bugun = date(2026, 12, 1)

    liste = {"satirlar": [{"musteri": f"Musteri-0{n}", "acik": {"alarm": 18}} for n in range(1, 6)] + [{"musteri": "Musteri-06", "acik": {"alarm": 2}}]}  # ilk 5 = 90 / 100 alarm
    uyari = {"satirlar": [{"musteri": "Musteri-02", "puan": 70, "seviye": "kritik"}, {"musteri": "Musteri-05", "puan": 40, "seviye": "yuksek"}, {"musteri": "Musteri-06", "puan": 20, "seviye": "izle"}]}

    def calistir(musteri):
        ozet = {"musteri": musteri, "erken_uyari": {"kritik": 1, "yuksek": 1}, "acik": {"alarm": 100}, "en_riskli": []}
        _arac_taklidi(monkeypatch, {"portfoy_ozeti": ozet, "erken_uyari_listesi": uyari, "musteri_listesi": liste, "ekip_yuku": {"ekip": {"tam": 2}, "tamlar": []}})
        return bulgu.portfoy_analizi(B())

    buyuk = calistir(bulgu.PORTFOY_EN_AZ)
    toplanma = next(x for x in buyuk.bulgular if x.baslik == "Açık alarmlar birkaç müşteride toplanıyor")
    assert "%90 kadarı ilk 5 müşteride" in toplanma.kanit
    kucuk = calistir(bulgu.PORTFOY_EN_AZ - 1)  # 19 musterilik portfoyde ilk 5'in payi zaten buyuk: bulgu uretilmez
    assert "Açık alarmlar birkaç müşteride toplanıyor" not in _basliklar(kucuk.bulgular)
    erken = next(x for x in kucuk.bulgular if "erken uyarılı" in x.baslik)  # seviye ham kod degil okunur ad: 'yuksek' / 'izle' degil
    assert "(puan 40, yüksek)" in erken.kanit and "(puan 20, izleme)" in erken.kanit and "yuksek" not in erken.kanit and "izle)" not in erken.kanit


def test_devre_bulgulari_musteri_basina_ile_sinirlanir_kesilen_ve_degerlendirilmeyen_devreler_eksik_veriye_yazilir(monkeypatch):
    def o(ci, e):
        return {"ci": ci, "donem": "2026-11", "erisilebilirlik": e, "paket_kaybi": 0.0, "olcum_saati": 600}

    detay = {"musteri": "Musteri-01", "segment": "SA", "skor": 88.0, "skor_kriterleri": [], "acik": {}, "erken_uyari": {}, "rapor_muaf": True, "son_raporlar": []}
    bos = {"donemler": [], "ci": [], "toplam_kayit": 0, "kategoriler": [], "en_eski_acik_kayitlar": []}
    dev = {"devre_sayisi": 15, "olcumler": [o("A", 0.998), o("B", 0.98), o("C", 0.9985), o("D", 0.97)]}
    _arac_taklidi(monkeypatch, {**{k: bos for k in ("kayit_trendi", "ci_kirilimi", "kategori_dagilimi", "acik_kayitlar")}, "musteri_detayi": detay, "devre_performansi": dev,
                                "portfoy_ozeti": {"musteri": 10, "en_riskli": []}, "musteri_listesi": {"satirlar": []}})
    s = bulgu.musteri_analizi(_SahteBaglam(), type("C", (), {})())
    devre = [x for x in s.bulgular if x.kaynak == "devre_performansi"]
    assert [x.kanit.split(" ")[0] for x in devre] == ["D", "B", "A"]  # en kotu 3, siddete gore
    assert "4 devre bulgusundan en önemli 3 tanesi gösteriliyor." in s.eksik  # sessizce atilmaz
    assert "Tanımlı devre sayısı 15; yalnız ilk 12 devre değerlendirildi." in s.eksik


def test_rapor_metni_bolumleri_ve_yorum_girdisi_kisaltmasi():
    s = bulgu.Sonuc(kod="Musteri-01", ozet_satiri="Musteri-01: 2 bulgu.")
    s.bulgular = [
        bulgu.Bulgu("yuksek", "Birinci", "kanit nw_li_cust_ailebakanligisiddetonlemebitlisttmempls_nw_rt_ne40_01.25erzm", "ci_kirilimi", "risk 1", "eylem 1", "izleme 1"),
        bulgu.Bulgu("dusuk", "İkinci", "kanit 2", "acik_kayitlar", "risk 2", "eylem 2"),
    ]
    s.eksik = ["Devre verisi yok."]
    r = bulgu.rapor_metni(s)
    assert [b for b in ("## Özet", "## Bulgular", "## Riskler", "## Öneriler", "## Eksik veri / belirsizlik") if b not in r] == []
    assert "**[Yüksek] Birinci**" in r and "(kaynak: CI kırılımı)" in r and "(kaynak: Açık kayıtlar)" in r and "ci_kirilimi" not in r  # kaynak: arac anahtari degil okunur ad
    assert "1. **Birinci:** risk 1" in r and "risk 2" not in r  # riskler yalniz yuksek / orta
    assert "İzleme ölçütü: izleme 1" in r and "- Devre verisi yok." in r and "kalibre edilmemiştir" in r
    g = bulgu.yorum_girdisi(s)
    assert "nw_li_cust_ailebakanligisiddetonlemebitlisttmempls_nw_rt_ne40_01.25erzm" not in g and "nw_li_cust_ailebakan…" in g  # uzun CI adi modele ilk 20 karakterle kisaltilir (token tasarrufu)
    assert "Birinci" in g and "İkinci" not in g  # dusuk oncelikli bulgu modele gitmez (gurultu; kucuk model bulgulari birbirine karistirir)
    sadece_dusuk = bulgu.Sonuc(kod="Musteri-02", ozet_satiri="Musteri-02: 5 bulgu.", bulgular=[bulgu.Bulgu("dusuk", f"Bulgu {n}", "k" * 400, "ekip_yuku", "r", "e") for n in range(5)])
    g2 = bulgu.yorum_girdisi(sadece_dusuk)
    assert g2.count("\n- [Düşük]") == 3 and all(len(satir) <= bulgu.YORUM_SATIR_SINIRI for satir in g2.splitlines()[1:])  # hepsi dusukse ilk 3; satir basina en cok 200 karakter
    cok = bulgu.Sonuc(kod="Musteri-03", ozet_satiri="x", bulgular=[bulgu.Bulgu("yuksek", f"B{n}", "kanit", "ekip_yuku", "r", "e") for n in range(9)])
    assert bulgu.yorum_girdisi(cok).count("\n- [Yüksek]") == bulgu.YORUM_EN_COK_BULGU  # en cok 4 bulgu


def test_yorum_onbellegi_musteriler_arasi_gercek_ad_sizdirmaz(monkeypatch):
    """Gercek olcumde yakalandi: iki farkli musterinin KODLU bulgulari birebir ayni ('Musteri-01 ... bulgu yok') olunca onbellek A'nin yorumunu B'ye veriyordu ve yorum
    GERCEK ADLA cozulmus saklandigindan B'nin analizinde A'nin adi gorunuyordu (yetkisiz musteri adi). Onbellekte artik yalniz ham (kodlu) metin durur."""
    from app.yz.takma import Takma

    monkeypatch.setenv("TAMLIFE_YZ_YEREL_ADRES", "http://127.0.0.1:8088")
    monkeypatch.setenv("TAMLIFE_YZ_YEREL_MODEL", "m")
    hizli.onbellegi_temizle()

    def rapor(ad):
        t = Takma("gercek")
        kod = t.kod("Musteri", 1, ad)
        s = bulgu.Sonuc(kod=kod, ozet_satiri=f"{kod} (SA, Finans): eşiği aşan bir bulgu yok; kayıt hacmi normal.")
        return hizli.Rapor(sonuc=s, metin="", yorum_girdisi=bulgu.yorum_girdisi(s), takma=t)

    cagri = []

    def mesaj(**k):
        cagri.append(k)
        return {"content": [{"type": "text", "text": "Musteri-01 için riskler düşük; izlemeye devam edin."}], "usage": {"input_tokens": 90, "output_tokens": 12}, "model": "m"}

    a = hizli.yorum(rapor("Alfa Holding A.Ş."), mesaj=mesaj)
    b = hizli.yorum(rapor("Beta Gıda Sanayi"), mesaj=mesaj)
    assert a["yorum"] == "Alfa Holding A.Ş. için riskler düşük; izlemeye devam edin." and a["onbellek"] is False
    assert b["yorum"] == "Beta Gıda Sanayi için riskler düşük; izlemeye devam edin." and b["onbellek"] is True and len(cagri) == 1  # model tek kez; ad HER ISTEGIN kendi defteriyle
    assert "Alfa" not in b["yorum"] and "Alfa" not in str(b)
    hizli.onbellegi_temizle()


def test_yorum_onbellegi_azami_boyutta_en_eskiyi_atar_ttl_asiminda_siler_bos_yorum_saklanmaz(monkeypatch):
    from app.yz.takma import Takma

    monkeypatch.setenv("TAMLIFE_YZ_YEREL_ADRES", "http://127.0.0.1:8088")
    monkeypatch.setenv("TAMLIFE_YZ_YEREL_MODEL", "m")
    monkeypatch.setattr(hizli, "ONBELLEK_EN_COK", 2)
    hizli.onbellegi_temizle()
    cagri: list[int] = []
    bos = {"acik": False}

    def mesaj(**k):
        cagri.append(1)
        return {"content": [] if bos["acik"] else [{"type": "text", "text": "Yorum."}], "usage": {}, "model": "m"}

    def rapor(n):
        s = bulgu.Sonuc(kod="Musteri-01", ozet_satiri=f"Musteri-01: {n} bulgu.")
        return hizli.Rapor(sonuc=s, metin="", yorum_girdisi=bulgu.yorum_girdisi(s), takma=Takma("gercek"))

    r1, r2, r3 = rapor(1), rapor(2), rapor(3)
    for r in (r1, r2, r3):
        hizli.yorum(r, mesaj=mesaj)
    assert len(cagri) == 3 and len(hizli._ONBELLEK) == 2  # azami 2: en eski (r1) atildi
    hizli.yorum(r2, mesaj=mesaj)
    hizli.yorum(r3, mesaj=mesaj)
    assert len(cagri) == 3  # r2 ve r3 onbellekte
    hizli.yorum(r1, mesaj=mesaj)
    assert len(cagri) == 4  # r1 atilmisti: yeniden sorulur
    for k, (z, h) in list(hizli._ONBELLEK.items()):
        hizli._ONBELLEK[k] = (z - hizli.ONBELLEK_TTL_SN - 5, h)  # tum kayitlar zaman asimina ugradi
    hizli.yorum(r3, mesaj=mesaj)
    assert len(cagri) == 5 and len(hizli._ONBELLEK) == 1  # eskiler silindi, yeniden soruldu
    bos["acik"] = True
    bos_sonuc = hizli.yorum(rapor(9), mesaj=mesaj)
    assert bos_sonuc["yorum"] == "" and len(hizli._ONBELLEK) == 1  # bos yorum onbellege girmez (sonraki istek yeniden sorar)
    hizli.onbellegi_temizle()


def test_coz_ip_eposta_telefon_kodlari_ve_taninmayan_yazimlar_yorumu_dusurmez():
    from app.yz.takma import Takma

    t = Takma("gercek")
    ip, ep, tel = t.kod("IP", "10.1.2.3", "10.1.2.3"), t.kod("EPOSTA", "a@b.com", "a@b.com"), t.kod("TEL", "5551112233", "555 111 22 33")
    assert t.coz(f"{ip}, {ep} ve {tel}") == "10.1.2.3, a@b.com ve 555 111 22 33"
    assert t.coz("İP-01 / Eposta-01 / TEL-01") == "10.1.2.3 / a@b.com / 555 111 22 33"  # kucuk modelin Turkcelestirdigi yazimlar da geri konur
    assert t.coz("Muſteri-01 ve Tam-09 kodları") == "Muſteri-01 ve Tam-09 kodları"  # tanimsiz yazim ya da bilinmeyen kod: KeyError yok, metin aynen kalir


def test_saglayici_iptal_edilen_istegi_yeniden_denemez_ve_durum_ag_yoklamasi_yapmaz(monkeypatch):
    import urllib.error

    from app.yz import saglayici

    monkeypatch.setenv("TAMLIFE_YZ_YEREL_ADRES", "http://127.0.0.1:8088")
    monkeypatch.setenv("TAMLIFE_YZ_YEREL_MODEL", "m")
    cagri = []
    monkeypatch.setattr(saglayici.time, "sleep", lambda s: None)
    iptal_edildi = {"v": False}

    def iptal():
        return iptal_edildi["v"]

    # ilk istek gider ve kopar (iptalde uygulama olduruldu); bu sirada is iptal edilmistir -> eski surum 2 sn sonra istegi YENIDEN gonderirdi (hayalet istek): artik GONDERMEZ
    def kopuk_ve_iptal(*a):
        cagri.append(1)
        iptal_edildi["v"] = True
        raise urllib.error.URLError("kapandi")

    monkeypatch.setattr(saglayici, "_gonder", kopuk_ve_iptal)
    with pytest.raises(UygulamaHatasi) as e:
        saglayici.mesaj(mesajlar=[{"role": "user", "content": "x"}], iptal=iptal)
    assert e.value.kod == 409 and len(cagri) == 1  # hayalet istek yok
    iptal_edildi["v"] = True
    cagri.clear()
    with pytest.raises(UygulamaHatasi) as e2:
        saglayici.mesaj(mesajlar=[{"role": "user", "content": "x"}], iptal=iptal)
    assert e2.value.kod == 409 and cagri == []  # zaten iptalse hic gonderilmez

    # /yz/durum: yonetilen uygulama icin ag yoklamasi YOK (Windows'ta kapali porta baglanma ~2 sn: her cekmece acilisi bloklanirdi)
    monkeypatch.setattr(yerel_sunucu, "yonetiliyor", lambda: True)
    monkeypatch.setattr(yerel_sunucu, "saglikli", lambda *a, **k: (_ for _ in ()).throw(AssertionError("ag yoklamasi yapilmamali")))
    monkeypatch.setattr(yerel_sunucu, "_surec", None)
    assert yerel_sunucu.durum() == {"yonetilen": True, "calisiyor": False}


def test_tahmin_suresi_olcum_yokken_ayardan_olcum_varken_ortancadan(monkeypatch):
    hizli.onbellegi_temizle()
    monkeypatch.delenv("TAMLIFE_YZ_YORUM_TAHMIN_SN", raising=False)
    assert hizli.tahmin_sn() is None
    monkeypatch.setenv("TAMLIFE_YZ_YORUM_TAHMIN_SN", "660")
    assert hizli.tahmin_sn() == 660.0  # 4B model: ilk tiklamada bile gercekci tahmin
    monkeypatch.setenv("TAMLIFE_YZ_YORUM_TAHMIN_SN", "bozuk")
    assert hizli.tahmin_sn() is None
    monkeypatch.setenv("TAMLIFE_YZ_YORUM_TAHMIN_SN", "-5")
    assert hizli.tahmin_sn() is None
    hizli._son_sureler.extend([100.0, 300.0, 200.0])
    monkeypatch.setenv("TAMLIFE_YZ_YORUM_TAHMIN_SN", "660")
    assert hizli.tahmin_sn() == 200.0  # olcum birikince ortanca
    hizli.onbellegi_temizle()


def test_bilinmeyen_sayilar_uydurmayi_yakalar():
    assert hizli.bilinmeyen_sayilar("1. Aç. 2. 87 gün içinde; %63 pay; 170,8 gün", "pay %63 ve 170,8 gün") == ["87"]
    assert hizli.bilinmeyen_sayilar("3 adım ve 5 gün", "") == []  # tek haneli sayilar liste numarasi / yuvarlama sayilir
    assert hizli.bilinmeyen_sayilar("oran 4,5", "yok") == ["4,5"]
    assert hizli.bilinmeyen_sayilar("2026-10 döneminde 40 kayıt", "2026-10 döneminde 40 alarm") == []


# --- gercek veriyle musteri ve portfoy analizi -------------------------------------------------------------------------------------------
def test_musteri_analizi_gercek_veriyle_kanitli_bulgu_uretir():
    _, _, alfa, _, _ = _veri()
    kayit_ekle(alfa, "alarm", gun_once=40, durum="open", adet=12, ci="nw_li_cust_alfa_01_nw_rt_ne80", kategori="AVAILABILITY")  # eski acik + tek CI'da yogunlasma
    kayit_ekle(alfa, "alarm", gun_once=10, durum="closed", adet=1, ci="nw_li_cust_alfa_03_nw_rt_ne10", kategori="AVAILABILITY")  # 3. CI: yogunlasma icin en az 3 farkli CI gerekir
    with oturum() as db:
        s = bulgu.musteri_analizi(_baglam(db), db.get(Customer, alfa))
    basliklar = _basliklar(s.bulgular)
    # ailenin (cati + istirak) ACIK alarm sayisi kayitlardan: 6 + 12 = 18 (cati sayaci degil), en eskisi 40 gun: birikim 'dusuk' (>= 100 olsa 'orta')
    assert "Tek CI'da yoğunlaşma (tekrarlayan arıza)" in basliklar and "Çok sayıda kapanmamış alarm" in basliklar
    birikim = next(x for x in s.bulgular if x.baslik.startswith("Çok sayıda kapanmamış"))
    assert birikim.seviye == "dusuk" and "18 açık alarm var" in birikim.kanit
    assert s.bulgular[0].seviye == "yuksek" and s.ozet_satiri.startswith("Musteri-01 (SA, Finans, final skor 88)")
    assert [x.seviye for x in s.bulgular] == sorted((x.seviye for x in s.bulgular), key=lambda k: bulgu.SEVIYE_SIRASI[k])  # onem sirasi
    araclar_ = [a["arac"] for a in s.adimlar]
    assert araclar_[0] == "musteri_detayi" and {"kayit_trendi", "ci_kirilimi", "acik_kayitlar", "devre_performansi", "portfoy_ozeti", "musteri_listesi"} <= set(araclar_)
    assert not any(a["hata"] for a in s.adimlar) and all(a["tur"] == "arac" and a["ms"] >= 0 for a in s.adimlar)
    assert "Devre performans verisi yok (raporlanan devre tanımlı değil ya da ölçüm gelmedi)." in s.eksik
    r = bulgu.rapor_metni(s)
    assert "nw_li" not in r and "10.1.2.3" not in r  # takma modda CI adi ve IP raporda yok


def test_hizli_analiz_gorunmeyen_kart_404_ve_portfoy_yalniz_gorunenleri_kapsar():
    _, _, alfa, beta, _ = _veri()
    tam_a = Principal(username="tam_a", role="TeamMember", is_admin=False)
    with oturum() as db:
        with pytest.raises(UygulamaHatasi) as e:
            hizli.analiz(db, tam_a, beta)  # baskasinin karti
        assert e.value.kod == 404
        r = hizli.analiz(db, tam_a, None)
        assert "1 müşteri" in r.metin and "Beta" not in r.metin and r.bulgu_sayisi == len(r.sonuc.bulgular)
        musteri = hizli.analiz(db, tam_a, alfa, mod="gercek")
        assert "Alfa Holding" in musteri.metin and "Musteri-01" in musteri.yorum_girdisi and "Alfa Holding" not in musteri.yorum_girdisi  # modele kod gider, kullaniciya ad


def test_hizli_analiz_istirak_secilince_cati_gorunmuyorsa_403_ailenin_baskasina_ait_verisi_analize_girmez():
    """Yalniz istirak kullanicinin, cati baskasinin ise cati zorla gorunur kilinip ailenin DIGER istiraklerinin verisi analize sokulmamali (eski kod kilardi)."""
    a, b, alfa, *_ = _veri()
    enerji = musteri_ekle("Alfa Enerji", sahip=b, ust=alfa)  # cati Alfa tam_a'nin; bu istirak tam_b'nin
    musteri_ekle("Alfa Telekom", sahip=a, ust=alfa)  # ayni ailede tam_a'nin ikinci istiraki
    kayit_ekle(enerji, "sikayet", gun_once=20, durum="open", adet=2, kategori="Hat Arizasi")
    tam_a, tam_b = (Principal(username=ad, role="TeamMember", is_admin=False) for ad in ("tam_a", "tam_b"))
    with oturum() as db:
        with pytest.raises(UygulamaHatasi) as e:
            hizli.analiz(db, tam_b, enerji)
        assert e.value.kod == 403 and "çatı" in e.value.mesaj
        for kim, kart in ((tam_a, enerji), (tam_a, alfa), (Principal(username="yonetici", role="admin", is_admin=True), enerji)):  # cati sahibi ve yonetici: aile analizi
            r = hizli.analiz(db, kim, kart, mod="gercek")
            assert "Alfa Holding" in r.metin and any(x.baslik.startswith("Uzun süredir açık şikayet") for x in r.sonuc.bulgular)  # istiraktaki acik sikayet aileye dahil


# --- yerel uygulama yoneticisi ----------------------------------------------------------------------------------------------------------
@pytest.fixture()
def ortam(monkeypatch):
    for ad in ("TAMLIFE_YZ_YEREL_ADRES", "TAMLIFE_YZ_YEREL_MODEL", "TAMLIFE_YZ_YEREL_UYGULAMA", "TAMLIFE_YZ_YEREL_MODEL_DOSYASI", "TAMLIFE_YZ_YEREL_IPLIK", "TAMLIFE_YZ_YEREL_BAGLAM", "TAMLIFE_YZ_BOSTA_DK", "TAMLIFE_YZ_BASLATMA_SN"):
        monkeypatch.delenv(ad, raising=False)
    yerel_sunucu._surec = None
    yield monkeypatch
    yerel_sunucu._surec = None


def _dosyalar(tmp_path):
    exe = tmp_path / "llama" / "llama-server.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"x")
    model = tmp_path / "model.gguf"
    model.write_bytes(b"x")
    return exe, model


class _Surec:
    """subprocess.Popen yerine gecen sahte surec."""

    olusanlar: ClassVar[list[tuple[list[str], dict]]] = []

    def __init__(self, komut, **k):
        _Surec.olusanlar.append((komut, k))
        self.durdu = False

    def poll(self):
        return 0 if self.durdu else None

    def terminate(self):
        self.durdu = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.durdu = True


def test_yerel_sunucu_yalniz_ayarliysa_ve_bu_makinedeyse_yonetilir_komut_dogru(ortam, tmp_path):
    ortam.setattr(yerel_sunucu, "saglikli", lambda *a, **k: False)  # durum() yonetilmeyen uygulama icin ag yoklar: kurumsal agdaki 10.20.30.40'a gercek istek gitmesin
    exe, model = _dosyalar(tmp_path)
    assert yerel_sunucu.yonetiliyor() is False
    ortam.setenv("TAMLIFE_YZ_YEREL_ADRES", "http://127.0.0.1:8088")
    ortam.setenv("TAMLIFE_YZ_YEREL_UYGULAMA", str(exe))
    assert yerel_sunucu.yonetiliyor() is False  # model dosyasi yok
    ortam.setenv("TAMLIFE_YZ_YEREL_MODEL_DOSYASI", str(model))
    assert yerel_sunucu.yonetiliyor() is True and yerel_sunucu.kok_adres() == "http://127.0.0.1:8088"
    k = yerel_sunucu._komut()
    deger = lambda bayrak: k[k.index(bayrak) + 1]
    assert k[0] == str(exe) and deger("-m") == str(model) and deger("--host") == "127.0.0.1" and deger("--port") == "8088"
    assert deger("-t") == "3" and deger("-c") == "2048" and deger("-np") == "1" and "--cache-prompt" in k  # panele cekirdek birakir, kucuk baglam, tek yuva
    ortam.setenv("TAMLIFE_YZ_YEREL_IPLIK", "2")
    ortam.setenv("TAMLIFE_YZ_YEREL_BAGLAM", "4096")
    k = yerel_sunucu._komut()
    assert k[k.index("-t") + 1] == "2" and k[k.index("-c") + 1] == "4096"
    ortam.setenv("TAMLIFE_YZ_YEREL_ADRES", "http://10.20.30.40:8088")
    assert yerel_sunucu.yonetiliyor() is False  # baska makinedeki uygulamayi panel baslatamaz
    assert yerel_sunucu.durum()["yonetilen"] is False


def test_hazirla_baslatir_dusuk_oncelik_saglikli_olunca_doner_ve_durdurur(ortam, tmp_path):
    exe, model = _dosyalar(tmp_path)
    for ad, v in (("TAMLIFE_YZ_YEREL_ADRES", "http://127.0.0.1:8088"), ("TAMLIFE_YZ_YEREL_UYGULAMA", str(exe)), ("TAMLIFE_YZ_YEREL_MODEL_DOSYASI", str(model))):
        ortam.setenv(ad, v)
    _Surec.olusanlar = []
    ortam.setattr(yerel_sunucu.subprocess, "Popen", _Surec)
    ortam.setattr(yerel_sunucu, "_is_nesnesine_bagla", lambda s: None)
    ortam.setattr(yerel_sunucu, "_bekciyi_baslat", lambda: None)
    ortam.setattr(yerel_sunucu.time, "sleep", lambda s: None)
    yanitlar = iter([False, False, False, True])  # hazirla basi, dongu: yukleniyor, yukleniyor, hazir
    ortam.setattr(yerel_sunucu, "saglikli", lambda *a, **k: next(yanitlar, True))
    yerel_sunucu.hazirla(bekle=30)
    assert len(_Surec.olusanlar) == 1
    if sys.platform == "win32":
        assert _Surec.olusanlar[0][1]["creationflags"] & yerel_sunucu.ONCELIK_SINIFI == 0x40  # IDLE: panel (BelowNormal) her zaman onde gelir; model yalniz bos islemciyi kullanir
    yerel_sunucu.hazirla(bekle=30)  # zaten saglikli: yeni surec baslatilmaz
    assert len(_Surec.olusanlar) == 1
    assert yerel_sunucu.durdur() is True and yerel_sunucu._surec is None and yerel_sunucu.durdur() is False


def test_hazirla_iptal_edilmis_isi_ne_yoklar_ne_baslatir_yoklama_sirasinda_gelen_iptal_de_baslatmayi_engeller(ortam, tmp_path):
    exe, model = _dosyalar(tmp_path)
    for ad, v in (("TAMLIFE_YZ_YEREL_ADRES", "http://127.0.0.1:8088"), ("TAMLIFE_YZ_YEREL_UYGULAMA", str(exe)), ("TAMLIFE_YZ_YEREL_MODEL_DOSYASI", str(model))):
        ortam.setenv(ad, v)
    _Surec.olusanlar = []
    ortam.setattr(yerel_sunucu.subprocess, "Popen", _Surec)
    ortam.setattr(yerel_sunucu, "_is_nesnesine_bagla", lambda s: None)
    ortam.setattr(yerel_sunucu, "_bekciyi_baslat", lambda: None)
    ortam.setattr(yerel_sunucu.time, "sleep", lambda s: None)
    yoklama: list[int] = []
    ortam.setattr(yerel_sunucu, "saglikli", lambda *a, **k: yoklama.append(1) or False)
    yerel_sunucu.hazirla(bekle=5, iptal=lambda: True)  # zaten iptal: hemen doner
    assert yoklama == [] and _Surec.olusanlar == [] and yerel_sunucu._surec is None
    durum = {"iptal": False}
    ortam.setattr(yerel_sunucu, "saglikli", lambda *a, **k: durum.update(iptal=True) or False)  # yoklama sirasinda iptal gelir (iptal isleyicisi durdur'u zaten cagirmis olabilir)
    yerel_sunucu.hazirla(bekle=5, iptal=lambda: durum["iptal"])
    assert _Surec.olusanlar == [] and yerel_sunucu._surec is None  # iptalden sonra yetim uygulama baslatilmaz


def test_durdur_baska_istekler_de_kullaniyorsa_dokunmaz_yalniz_iptal_edilenin_istegi_varsa_kapatir(ortam):
    sahte = _Surec([])
    yerel_sunucu._surec = sahte
    with yerel_sunucu.kullanimda(), yerel_sunucu.kullanimda():  # biri iptal edilen isin, digeri baska isin istegi
        assert yerel_sunucu.durdur(en_cok_kullanan=1) is False and not sahte.durdu and yerel_sunucu._surec is sahte
    with yerel_sunucu.kullanimda():  # yalniz iptal edilenin kendi istegi
        assert yerel_sunucu.durdur(en_cok_kullanan=1) is True and sahte.durdu and yerel_sunucu._surec is None


def test_hazirla_baslamazsa_ve_yonetilmeyip_ulasilamazsa_sade_502(ortam, tmp_path):
    ortam.setattr(yerel_sunucu, "saglikli", lambda *a, **k: False)
    ortam.setenv("TAMLIFE_YZ_YEREL_ADRES", "http://127.0.0.1:8088")
    with pytest.raises(UygulamaHatasi) as e:
        yerel_sunucu.hazirla(bekle=1)  # yonetilmiyor (yol ayari yok): yalniz adrese baglanilir
    assert e.value.kod == 502 and "çalışıyor mu" in e.value.mesaj and "8088" not in e.value.mesaj
    exe, model = _dosyalar(tmp_path)
    ortam.setenv("TAMLIFE_YZ_YEREL_UYGULAMA", str(exe))
    ortam.setenv("TAMLIFE_YZ_YEREL_MODEL_DOSYASI", str(model))

    class Olu(_Surec):
        def poll(self):
            return 1  # acilir acilmaz kapandi (model dosyasi bozuk / bellek yetersiz)

    ortam.setattr(yerel_sunucu.subprocess, "Popen", Olu)
    ortam.setattr(yerel_sunucu, "_is_nesnesine_bagla", lambda s: None)
    ortam.setattr(yerel_sunucu, "_bekciyi_baslat", lambda: None)
    ortam.setattr(yerel_sunucu.time, "sleep", lambda s: None)
    with pytest.raises(UygulamaHatasi) as e2:
        yerel_sunucu.hazirla(bekle=5)
    assert e2.value.kod == 502 and "başlatılamadı" in e2.value.mesaj and str(model) not in e2.value.mesaj  # yol ve ham hata gosterilmez


class _SaglikSunucusu:
    """Yerel sahte saglik ucu: yol -> durum kodu (verilmeyen yol 404). Gercek HTTP: saglikli()'nin urllib kollari sahtelenmeden sinanir."""

    def __init__(self, kodlar):
        import http.server
        import threading

        class Isleyici(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(kodlar.get(self.path, 404))
                self.send_header("content-length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        self.sunucu = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Isleyici)
        self.port = self.sunucu.server_address[1]
        threading.Thread(target=self.sunucu.serve_forever, daemon=True).start()

    def kapat(self):
        self.sunucu.shutdown()
        self.sunucu.server_close()


def test_saglikli_yukleniyor_503_ve_sonraki_yol_404_ile_baglanti_hatasi_kollari(ortam):
    kodlar = {"/health": 200}
    s = _SaglikSunucusu(kodlar)
    try:
        ortam.setenv("TAMLIFE_YZ_YEREL_ADRES", f"http://127.0.0.1:{s.port}/v1")
        assert yerel_sunucu.saglikli() is True
        kodlar["/health"] = 503
        assert yerel_sunucu.saglikli() is False  # model yukleniyor: hazir degil
        kodlar.update({"/health": 404, "/v1/models": 200})
        assert yerel_sunucu.saglikli() is True  # Ollama / LM Studio: kokte /health yok, /v1/models var
        kodlar["/v1/models"] = 500
        assert yerel_sunucu.saglikli() is False
    finally:
        s.kapat()
    assert yerel_sunucu.saglikli(0.5) is False  # uygulama kapali: baglanti hatasi
    ortam.delenv("TAMLIFE_YZ_YEREL_ADRES")
    assert yerel_sunucu.saglikli() is False  # adres ayarli degil


def test_hazirla_model_zamaninda_yuklenmezse_sade_502_surec_yuklenmeye_devam_eder(ortam, tmp_path):
    exe, model = _dosyalar(tmp_path)
    for ad, v in (("TAMLIFE_YZ_YEREL_ADRES", "http://127.0.0.1:8088"), ("TAMLIFE_YZ_YEREL_UYGULAMA", str(exe)), ("TAMLIFE_YZ_YEREL_MODEL_DOSYASI", str(model))):
        ortam.setenv(ad, v)
    _Surec.olusanlar = []
    ortam.setattr(yerel_sunucu.subprocess, "Popen", _Surec)  # surec canli ama hic saglikli olmuyor (model buyuk / bellek yetersiz)
    ortam.setattr(yerel_sunucu, "_is_nesnesine_bagla", lambda s: None)
    ortam.setattr(yerel_sunucu, "_bekciyi_baslat", lambda: None)
    ortam.setattr(yerel_sunucu.time, "sleep", lambda s: None)
    ortam.setattr(yerel_sunucu, "saglikli", lambda *a, **k: False)
    with pytest.raises(UygulamaHatasi) as e:
        yerel_sunucu.hazirla(bekle=0.05)
    assert e.value.kod == 502 and "zamanında yüklenemedi" in e.value.mesaj and str(model) not in e.value.mesaj
    assert yerel_sunucu._surec is not None and yerel_sunucu._surec.poll() is None  # kapatilmaz: yuklenmeye devam eder, bosta bekcisi kapatir


@pytest.mark.skipif(sys.platform != "win32", reason="Windows is nesnesi")
def test_is_nesnesine_bagla_gercek_surecle_is_nesnesi_kurulur(ortam):
    """ctypes yapilari / imzalari yanlis ya da izin yoksa AssignProcessToJobObject sessizce basarisiz olur (hata yalniz uyari yazilir) ve panel cokunce llama-server
    yetim kalip islemciyi tutardi (2026-12-01'de yasanan sinif sorun); bu test gercek bir surecle is nesnesinin kuruldugunu dogrular."""
    import subprocess

    surec = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ortam.setattr(yerel_sunucu, "_is_nesnesi", None)
        yerel_sunucu._is_nesnesine_bagla(surec)
        assert yerel_sunucu._is_nesnesi, "is nesnesi kurulamadi (ctypes yapilari ya da izin)"
    finally:
        surec.kill()
        surec.wait()


def test_bosta_kapanma_karari_mesgul_ya_da_kapali_ayarda_asla_kapatmaz(ortam):
    ortam.setenv("TAMLIFE_YZ_BOSTA_DK", "1")
    yerel_sunucu._son_kullanim = time.monotonic() - 3600  # bir saattir bosta
    assert yerel_sunucu.kapanmali_mi() is True
    with yerel_sunucu.kullanimda():  # model istegi surerken (dakikalar surebilir) bosta sayilmaz
        assert yerel_sunucu._kullanan == 1 and yerel_sunucu.kapanmali_mi() is False
    assert yerel_sunucu._kullanan == 0 and yerel_sunucu.kapanmali_mi() is False  # istek biter bitmez bosta sayaci yeniden baslar
    yerel_sunucu._son_kullanim = time.monotonic() - 3600
    ortam.setenv("TAMLIFE_YZ_BOSTA_DK", "0")
    assert yerel_sunucu.kapanmali_mi() is False  # 0: acik kalir


def test_bekci_bosta_uygulamayi_kapatir(ortam):
    sahte = _Surec([])
    ortam.setattr(yerel_sunucu.time, "sleep", lambda s: None)
    ortam.setenv("TAMLIFE_YZ_BOSTA_DK", "1")
    yerel_sunucu._surec = sahte
    yerel_sunucu._son_kullanim = time.monotonic() - 3600
    yerel_sunucu._bekle()  # bir tur: bosta suresi dolmus -> kapatir ve doner
    assert sahte.durdu and yerel_sunucu._surec is None

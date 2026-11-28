# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""Kapasite (efor) modeli ve Excel atama modeli DEMO: saf hesap, canli veri hesabi, API yetkisi ve Excel okuma (2026-11-28)."""

from __future__ import annotations

import io
from datetime import date

import pytest
from conftest import giris, kullanici_ekle, musteri_ekle
from openpyxl import Workbook
from sqlalchemy import delete, update

from app.db import oturum
from app.models import Customer, ScoringExclusion
from app.skor import excel_atama, kapasite

P = kapasite.parametreleri_coz(None)


# --- parametreler -------------------------------------------------------------------------------------------------------------------
def test_parametreler_varsayilan_ve_gecersiz_kilma():
    assert kapasite.parametreleri_coz(None) == kapasite.VARSAYILAN
    p = kapasite.parametreleri_coz(
        {"idari_pay": "0,5", "hedef_doluluk": "0.7", "bilinmeyen": 1}
    )
    assert p["idari_pay"] == 0.5 and p["hedef_doluluk"] == 0.7 and "bilinmeyen" not in p


@pytest.mark.parametrize(
    "anahtar",
    ["gunluk_saat", "idari_pay", "hedef_doluluk", "denge_bandi", "rapor_saat"],
)
def test_sinir_disi_ve_sayi_olmayan_deger_yok_sayilir(anahtar):
    for kotu in ("-1", "9999", "abc", None, ""):
        assert (
            kapasite.parametreleri_coz({anahtar: kotu})[anahtar]
            == kapasite.VARSAYILAN[anahtar]
        )


# --- musteri eforu ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("skor", "beklenen"),
    [
        (95, "yuksek"),
        (85, "yuksek"),
        (84.9, "orta"),
        (70, "orta"),
        (69.9, "standart"),
        (None, "orta"),
        (0, "orta"),
    ],
)
def test_kademe_esikleri(skor, beklenen):
    assert kapasite.kademe(skor, P) == beklenen


def test_efor_bilesenleri_ve_toplam():
    # 12 ay: 120 sikayet x45dk + 240 talep x30dk = 12.600 dk x %10 = 1.260 dk / 12 ay = 8,75 saat; alarm 600/12=50 x2dk = 1,67 saat
    m = {
        "skor": 90,
        "sikayet": 120,
        "talep": 240,
        "alarm": 600,
        "lokasyon": 100,
        "servis": 5,
        "rapor": True,
    }
    e = kapasite.musteri_saati(m, P, 12.0)
    assert e["kademe"] == "yuksek" and e["taban"] == P["kademe_yuksek_saat"]
    assert e["insan"] == pytest.approx(
        ((120 * 45 + 240 * 30) * 0.10) / 60 / 12, abs=0.01
    )
    assert e["alarm"] == pytest.approx(50 * 2 / 60, abs=0.01)
    assert e["karmasiklik"] == pytest.approx(100 * 0.01 + 5 * 0.2, abs=0.01)
    assert e["rapor"] == P["rapor_saat"]
    assert e["saat"] == pytest.approx(
        e["taban"] + e["insan"] + e["alarm"] + e["karmasiklik"] + e["rapor"], abs=0.02
    )


def test_alarm_ve_insan_kaydi_tavanlidir_rapor_yoksa_sifir():
    m = {
        "skor": 50,
        "sikayet": 10**6,
        "talep": 10**6,
        "alarm": 10**9,
        "lokasyon": 10**6,
        "servis": 100,
        "rapor": False,
    }
    e = kapasite.musteri_saati(m, P, 11.0)
    assert (
        e["alarm"] == P["alarm_tavan_saat"]
        and e["insan"] == P["insan_tavan_saat"]
        and e["karmasiklik"] == P["karmasiklik_tavan"]
    )
    assert e["rapor"] == 0 and e["kademe"] == "standart"


def test_bos_musteri_yalniz_taban():
    e = kapasite.musteri_saati({"skor": None}, P, 1.0)
    assert (
        e["saat"] == P["kademe_orta_saat"]
        and e["insan"] == e["alarm"] == e["karmasiklik"] == e["rapor"] == 0
    )


def test_yil_basi_gecen_ay_en_az_bir():
    # ocakta ay sayisi 1'in altina inmez: sayac / 0,07 ay sacma buyuk saat uretmesin
    assert (
        kapasite.musteri_saati({"sikayet": 10}, P, 0.07)["insan"]
        == kapasite.musteri_saati({"sikayet": 10}, P, 1.0)["insan"]
    )


# --- denge istatistigi --------------------------------------------------------------------------------------------------------------
def test_istatistik_esit_dagilim_ve_bant():
    s = kapasite.istatistik([1.0, 1.0, 1.0, 1.0], 0.1)
    assert s["cv"] == 0 and s["gini"] == 0 and s["oran"] == 1 and s["bant_ici"] == 4
    k = kapasite.istatistik([0.5, 1.0, 1.0, 1.5], 0.1)  # ort 1: 0,5 ve 1,5 bant disi
    assert k["bant_ici"] == 2 and k["oran"] == 3 and k["cv"] > 0.3
    assert kapasite.istatistik([], 0.1)["adet"] == 0


@pytest.mark.parametrize(
    ("doluluk", "beklenen"),
    [
        (1.2, "asiri"),
        (0.9, "yuksek"),
        (0.8, "dengeli"),
        (0.6, "dengeli"),
        (0.59, "dusuk"),
    ],
)
def test_doluluk_durumu(doluluk, beklenen):
    assert kapasite.durum(doluluk, P) == beklenen


# --- dengeleme ----------------------------------------------------------------------------------------------------------------------
def _yuk(tamlar, musteriler, oneriler):
    sahip = {m: s for m, (s, _) in musteriler.items()}
    saat = {m: h for m, (_, h) in musteriler.items()}
    for o in oneriler:
        sahip[o["musteri_id"]] = o["kime"]
        if o["karsi_musteri_id"]:
            sahip[o["karsi_musteri_id"]] = o["kimden"]
    yuk = dict.fromkeys(tamlar, 0.0)
    for m, s in sahip.items():
        yuk[s] += saat[m]
    return yuk


def test_dengeleme_yuku_banda_indirir_ve_en_az_tasir():
    tamlar = {1: 100.0, 2: 100.0, 3: 100.0}
    musteriler = (
        {i: (1, 12.0) for i in range(1, 7)}
        | {i: (2, 8.0) for i in range(7, 10)}
        | {10: (3, 6.0)}
    )  # 72 / 24 / 6
    oneriler, yuk = kapasite.dengele(tamlar, musteriler, 0.10, 12)
    assert oneriler and len(oneriler) <= 6
    ort = sum(yuk.values()) / 3
    assert all(abs(v / ort - 1) <= 0.10 for v in yuk.values())
    assert yuk == pytest.approx(
        _yuk(tamlar, musteriler, oneriler)
    )  # oneri listesi yuklerle tutarli
    tasinan = [o["musteri_id"] for o in oneriler] + [
        o["karsi_musteri_id"] for o in oneriler if o["karsi_musteri_id"]
    ]
    assert len(tasinan) == len(set(tasinan))  # bir musteri en cok bir kez hareket eder


def test_dengeli_dagilimda_oneri_yok_ve_tasima_siniri_uygulanir():
    tamlar = {1: 100.0, 2: 100.0}
    dengeli = {1: (1, 10.0), 2: (2, 10.0)}
    assert kapasite.dengele(tamlar, dengeli, 0.10, 12)[0] == []
    dengesiz = {i: (1, 10.0) for i in range(1, 9)}
    assert len(kapasite.dengele(tamlar, dengesiz, 0.02, 2)[0]) == 2
    assert kapasite.dengele(tamlar, dengesiz, 0.02, 0)[0] == []


def test_dengeleme_kapasiteye_oranlidir():
    # 2. TAM'in kapasitesi yarim (izinli): yuk de yarim olmali
    tamlar = {1: 100.0, 2: 50.0}
    musteriler = {i: (1, 10.0) for i in range(1, 10)}  # 90 saat hepsi 1. TAM'da
    _, yuk = kapasite.dengele(tamlar, musteriler, 0.10, 12)
    assert yuk[1] == pytest.approx(60, abs=10) and yuk[2] == pytest.approx(30, abs=10)
    assert yuk[1] / 100 == pytest.approx(yuk[2] / 50, abs=0.15)


def test_sahipsiz_musteri_dengelemeye_girmez_ve_kapasitesiz_tam_alinmaz():
    tamlar = {1: 100.0, 2: 0.0}  # 2. TAM tum ay izinde
    musteriler = {1: (1, 10.0), 2: (99, 50.0)}  # 99 = TAM disi sahip
    oneriler, yuk = kapasite.dengele(tamlar, musteriler, 0.10, 12)
    assert oneriler == [] and 2 not in yuk and yuk[1] == 10.0


def test_sifirdan_dagitim_dengelidir():
    tamlar = {1: 100.0, 2: 100.0, 3: 100.0}
    musteriler = {
        i: (1, float(h))
        for i, h in enumerate([20, 18, 15, 12, 10, 9, 8, 6, 4, 3, 2, 1], 1)
    }
    yuk, atama = kapasite.sifirdan_dagit(tamlar, musteriler)
    assert set(atama) == set(musteriler) and max(yuk.values()) - min(yuk.values()) <= 2


# --- canli veri hesabi ---------------------------------------------------------------------------------------------------------------
def _skor_yaz(musteri: int, skor: float) -> None:
    with oturum() as db:
        db.execute(update(Customer).where(Customer.id == musteri).values(score=skor))
        db.commit()


def _ekip():
    a, b = kullanici_ekle("tam_a"), kullanici_ekle("tam_b")
    for i in range(5):
        _skor_yaz(musteri_ekle(f"Agir Musteri {i}", sahip=a), 95)
    _skor_yaz(musteri_ekle("Hafif Musteri", sahip=b), 60)
    return a, b


def test_hesapla_tam_yuku_kapasite_ve_oneri():
    a, b = _ekip()
    sahipsiz = musteri_ekle("Sahipsiz Musteri")
    yonetici = kullanici_ekle("yonetici_x", "admin")
    _skor_yaz(musteri_ekle("Yoneticinin Musterisi", sahip=yonetici), 80)
    with oturum() as db:
        r = kapasite.hesapla(db, None, date(2026, 11, 10))
    assert r["ozet"]["tam"] == 2  # admin TAM sayilmaz
    assert r["ozet"]["atanmamis"] == 2 and sahipsiz  # sahipsiz + yonetici sahipli
    satir = {t["id"]: t for t in r["tamlar"]}
    # kasim 2026: 21 hafta ici gun x 8 saat x (1 - 0,30) = 117,6
    assert satir[a]["is_gunu"] == 21 and satir[a]["kapasite"] == pytest.approx(117.6)
    assert satir[a]["musteri"] == 5 and satir[a]["kademeler"]["yuksek"] == 5
    assert satir[a]["saat"] == pytest.approx(
        5 * (P["kademe_yuksek_saat"] + P["rapor_saat"]), abs=0.5
    )  # kayit sayaci yok: taban + rapor
    assert (
        satir[a]["doluluk"] > satir[b]["doluluk"] and r["tamlar"][0]["id"] == a
    )  # en dolu ustte
    assert r["denge"]["sonra"]["cv"] <= r["denge"]["once"]["cv"]
    assert (
        r["oneriler"]
        and r["oneriler"][0]["kimden"] == "tam_a"
        and r["oneriler"][0]["kime"] == "tam_b"
    )
    assert r["denge"]["sifirdan"]["cv"] <= r["denge"]["sonra"]["cv"] + 1e-9


def test_puanlama_disi_personel_hesaba_girmez_ve_parametre_etkisi():
    a, _ = _ekip()
    with oturum() as db:
        db.execute(delete(ScoringExclusion))
        db.add(ScoringExclusion(user_id=a, set_by="test"))
        db.commit()
        try:
            r = kapasite.hesapla(db, {"idari_pay": "0.5"}, date(2026, 11, 10))
        finally:
            db.execute(delete(ScoringExclusion))
            db.commit()
    assert r["ozet"]["tam"] == 1 and all(t["id"] != a for t in r["tamlar"])
    assert r["ozet"]["atanmamis"] == 5  # dislanan TAM'in musterileri atanmamis
    assert r["tamlar"][0]["kapasite"] == pytest.approx(
        21 * 8 * 0.5
    )  # istek parametresi yalniz bu hesaba uygulandi


def test_bos_panelde_hesap_cokmez():
    with oturum() as db:
        r = kapasite.hesapla(db, None, date(2026, 11, 10))
    assert (
        r["ozet"]["tam"] == 0
        and r["tamlar"] == []
        and r["oneriler"] == []
        and r["ozet"]["ekip_doluluk"] == 0
    )


# --- API ----------------------------------------------------------------------------------------------------------------------------
def test_model_ucu_admin_gorur_personel_goremez(istemci):
    kullanici_ekle("yonetici", "admin")
    kullanici_ekle("tcpers")
    _ekip()
    assert istemci.get("/api/v1/skor/model").status_code in (401, 403)
    assert giris(istemci, "tcpers").status_code == 200
    assert istemci.get("/api/v1/skor/model").status_code == 403
    istemci.cookies.clear()
    assert giris(istemci, "yonetici").status_code == 200
    r = istemci.get(
        "/api/v1/skor/model", params={"hedef_doluluk": "0.7", "en_cok_tasima": "1"}
    )
    assert r.status_code == 200
    d = r.json()["data"]
    assert (
        d["parametreler"]["hedef_doluluk"] == 0.7
        and len(d["oneriler"]) <= 1
        and d["ozet"]["tam"] == 3
    )  # tam_a, tam_b, tcpers


def test_model_sorgusu_hicbir_sey_yazmaz(istemci):
    kullanici_ekle("yonetici", "admin")
    _ekip()
    with oturum() as db:
        once = [
            (c.id, c.owner_id, c.score)
            for c in db.query(Customer).order_by(Customer.id)
        ]
    giris(istemci, "yonetici")
    assert istemci.get("/api/v1/skor/model").status_code == 200
    with oturum() as db:
        assert [
            (c.id, c.owner_id, c.score)
            for c in db.query(Customer).order_by(Customer.id)
        ] == once  # atama ve skor degismedi


# --- Excel atama modeli --------------------------------------------------------------------------------------------------------------
def _xlsx(satirlar, baslik=None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "1-Müşteri Listesi"
    ws.append(
        baslik
        or [
            "Müşteri ID",
            "Müşteri Adı",
            "Atanan TAM",
            "Altyapı Skoru\n(%30) [3-5-10]",
            "Operasyonel Skor\n(%35) [3-5-10]",
            "Stratejik Skor\n(%35) [3-5-10]",
            "Ağırlıklı Toplam Puan",
            "Hizmet Segmenti",
        ]
    )
    for s in satirlar:
        ws.append(s)
    cikti = io.BytesIO()
    wb.save(cikti)
    return cikti.getvalue()


SATIRLAR = [
    [1, "Alfa Holding A.Ş.", "tam_a", 10, 10, 10, None, "SA"],
    [2, "Beta Gıda", "tam_a", 3, 3, 3, None, "MA"],
    [3, "Gama Banka", "tam_b", 5, 5, 5, None, "SA"],
    [4, "Delta", "tam_b", 5, 10, 3, None, "KAMU"],
]


def test_excel_oku_agirlik_puan_ve_atlanan():
    veri = _xlsx(
        [
            *SATIRLAR,
            [5, "Eksik Puanli", "tam_b", 5, None, 5, None, "SA"],
            [None, None, None, None, None, None, None, None],
        ]
    )
    o = excel_atama.oku(veri)
    assert o["agirlik"] == pytest.approx(
        {"altyapi": 0.30, "operasyonel": 0.35, "stratejik": 0.35}
    )
    assert (
        len(o["musteriler"]) == 4 and o["atlanan"] == 1
    )  # eksik puanli atlanir, bos satir sayilmaz
    assert o["musteriler"][0]["puan"] == pytest.approx(10.0) and o["musteriler"][3][
        "puan"
    ] == pytest.approx(6.05)


def test_excel_bicimi_tanimsizsa_400():
    with pytest.raises(Exception) as e:
        excel_atama.oku(_xlsx([], baslik=["a", "b", "c"]))
    assert getattr(e.value, "kod", getattr(e.value, "status_code", None)) == 400
    with pytest.raises(Exception) as e2:
        excel_atama.oku(b"xlsx degil")
    assert getattr(e2.value, "kod", getattr(e2.value, "status_code", None)) == 400


def test_ad_anahtari_ve_spearman():
    assert (
        excel_atama.ad_anahtari("ALFA Holding A.Ş.")
        == excel_atama.ad_anahtari("Alfa HOLDİNG anonim şirketi")
        == "alfa holding"
    )
    assert excel_atama.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == 1.0
    assert excel_atama.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == -1.0
    assert (
        excel_atama.spearman([1, 1, 1], [1, 2, 3]) is None
        and excel_atama.spearman([1, 2], [1, 2]) is None
    )


def test_excel_analizi_denge_ve_panel_eslesmesi():
    a, b = kullanici_ekle("tam_a"), kullanici_ekle("tam_b")
    for ad, sahip, skor in (
        ("Alfa Holding", a, 90),
        ("Beta Gıda", a, 60),
        ("Gama Banka", b, 80),
        ("Sadece Panelde", b, 70),
    ):
        _skor_yaz(musteri_ekle(ad, sahip=sahip), skor)
    with oturum() as db:
        r = excel_atama.analiz(db, _xlsx(SATIRLAR), "deneme.xlsx", date(2026, 11, 10))
    assert r["musteri"] == 4 and r["tam"] == 2 and r["agirlik"]["altyapi"] == 0.3
    yuk = {t["ad"]: t["yuk"] for t in r["tamlar"]}
    assert yuk["tam_a"] == pytest.approx(13.0) and yuk["tam_b"] == pytest.approx(
        5.0 + 6.05
    )
    k = r["karsilastirma"]
    assert (
        k["panel_musteri"] == 4
        and k["eslesen"] == 3
        and k["ayni_tam"] == 3
        and k["ayni_tam_orani"] == 1.0
    )  # "Delta" panelde yok
    assert k["ortak_tam"] == 2 and r["bant"] == 0.10
    assert {t["ad"] for t in r["tamlar"]} == {"tam_a", "tam_b"} and all(
        t["panel_doluluk"] is not None for t in r["tamlar"]
    )


def test_excel_ucu_okur_kaydetmez_ve_yetki_ister(istemci):
    kullanici_ekle("yonetici", "admin")
    kullanici_ekle("tcpers")
    _skor_yaz(musteri_ekle("Alfa Holding", sahip=kullanici_ekle("tam_a")), 90)
    veri = _xlsx(SATIRLAR)
    assert istemci.put("/api/v1/skor/model/excel", content=veri).status_code in (
        401,
        403,
    )
    giris(istemci, "tcpers")
    assert istemci.put("/api/v1/skor/model/excel", content=veri).status_code == 403
    istemci.cookies.clear()
    giris(istemci, "yonetici")
    with oturum() as db:
        sayi = db.query(Customer).count()
    r = istemci.put(
        "/api/v1/skor/model/excel", params={"dosya": "deneme.xlsx"}, content=veri
    )
    assert r.status_code == 200 and r.json()["data"]["musteri"] == 4
    assert istemci.put("/api/v1/skor/model/excel", content=b"bozuk").status_code == 400
    with oturum() as db:
        assert (
            db.query(Customer).count() == sayi
        )  # Excel'deki musteriler panele YAZILMAZ

# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""Kapasite (efor) modeli - DEMO (2026-11-28 kullanici: "onerilen modeli mevcut panel verisiyle kur, butonla demo yapalim").

Sektor taramasinin ozeti (CSM / TAM kapasite planlamasi):
  * oran ("TAM basina X musteri") yerine SAAT: musteri basina aylik efor saati, TAM basina kullanilabilir saat
  * ONEM (kademe) ile EFOR ayri: kademe mevcut final skordan gelir; efor kademe tabani + canli veriden degisken kisim
  * kapasite = calisilabilir gun x gunluk saat x (1 - idari pay); doluluk = yuk / kapasite; hedef ~%80
  * denge: her TAM'in doluluk orani ekip ortalamasinin +-%10'unda; dagitim EN AZ TASIMAYLA (acgozlu tasi / takas)

2. surum (2026-11-28 kullanici): TAM'lar 8 saat calisir ama SPOC'tur: mesai disinda (17:00 sonrasi, hafta sonu) her an aranabilir ve
eskalasyon yapilabilir. NOBET SISTEMI YOKTUR; bu yuzden sabit nobet saati ya da nobet kapasitesi yoktur. Onun yerine ESKALASYON KURAL SETI:
  * her kayit (alarm / sikayet / talep) acildigi saate gore mesai ici / aksam (hafta ici mesai disi) / hafta sonu sayilir; oranlar gercek
    kayit saatlerinden (musteri bazinda; kaydi olmayan musteride ekip ortalamasi) gelir
  * MESAI ICI kayitlar normal efor hesabina girer; MESAI DISI kayitlar kural setiyle TAM'in aranma / eskalasyon beklentisine cevrilir:
      - mesai disi sikayet: olasilik x sure; mesai disi talep: olasilik x sure
      - mesai disi alarm: kritikligine gore cok dusuk olasilik x sure (tavanli)
      - dogrudan arama / eskalasyon beklentisi: kritikligine gore aylik adet x sure (kayit olmasa da musteri TAM'a ulasabilir)
      - hafta sonu kayitlari `hafta_sonu_carpan` kat; sektor duyarliligi eskalasyon saatini carpar
  * mesai disi saat yukte `mesai_disi_carpan` kat sayilir (dinlenmeyi bolen is daha agirdir)
  * iletisim kritikligi (segment, kritik CI, erken uyari seviyesi, fatura) mesai icinde iletisim yukunu carpar, mesai disinda olasiliklari belirler
  * fatura hacmi (basamakli) ve aylik rapor suresi (rapor birimi sayisi x saat) yuke girer
Resmi tatil / sirket izni olan hafta ici gunler siniflamada mesai ici sayilir (kayit saatleri gun-saat kovasinda tutulur).

Varsayilan parametreler KALIBRE EDILMEMISTIR (planlama varsayimi): ekibin zaman olcumuyle ayarlanana kadar sonuc YON gosterir. Ekranda
parametreler gorunur ve denenebilir; hicbir sey KAYDEDILMEZ - panelin skoru, atamalari ve ayarlari degismez, hesap her istekte canli veriden
yapilir. Mevcut tablolar (util_source_summary, customer.score, onedesk_record, urun_tutar_ozet ...) yalniz okunur.
"""

from __future__ import annotations

import statistics
import threading
import time
from calendar import monthrange
from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import extract, func, select
from sqlalchemy.orm import Session

from app.models import (
    AppUser,
    Customer,
    CustomerCiFlag,
    OnedeskRecord,
    ScoringExclusion,
    UrunTutarOzet,
)
from app.musteri import erken_uyari
from app.musteri.servis import rapor_bekleniyor_mu
from app.ortak import normal
from app.skor import gunluk, servis
from app.skor.gunluk import TR
from app.takvim.servis import calisilabilir_gun

VARSAYILAN: dict[str, float] = {
    # --- kapasite
    "gunluk_saat": 8.0,  # calisma gunu (mesai)
    "idari_pay": 0.30,  # ic toplanti, rapor, idari is (sektor: %30-50; alt uc)
    "hedef_doluluk": 0.80,  # kuyruk kurami: ~%80 ustunde bekleme hizla artar
    "denge_bandi": 0.10,  # ekip ortalama doluluguna gore +-
    # --- mesai ve eskalasyon kural seti (SPOC: mesai disinda aranabilir / eskalasyon yapilabilir)
    "mesai_bas": 9.0,  # hafta ici mesai baslangic saati (Turkiye saati)
    "mesai_bit": 17.0,  # mesai bitis saati (8 saat); bunun disi ve hafta sonu = mesai disi
    "mesai_disi_carpan": 1.5,  # mesai disi saat, yuk hesabinda kac saat sayilir
    "hafta_sonu_carpan": 1.25,  # hafta sonu eskalasyonu, aksam eskalasyonuna gore ek agirlik
    "esk_sikayet_olasilik": 0.30,  # mesai disi acilan sikayetin TAM'a eskale olma olasiligi
    "esk_sikayet_dk": 30.0,  # eskalasyon basina dakika
    "esk_talep_olasilik": 0.10,
    "esk_talep_dk": 20.0,
    "esk_alarm_olasilik_kritik": 0.003,  # mesai disi acilan alarmin TAM'a eskale olma olasiligi, musteri kritikligine gore
    "esk_alarm_olasilik_yuksek": 0.0015,
    "esk_alarm_olasilik_orta": 0.0005,
    "esk_alarm_olasilik_standart": 0.0,
    "esk_alarm_dk": 45.0,
    "esk_alarm_tavan_saat": 4.0,  # musteri basina aylik alarm eskalasyon saati tavani
    "esk_cagri_kritik": 3.0,  # kayit olmasa da musterinin TAM'a ulasma / eskalasyon beklentisi (adet/ay), kritikligine gore
    "esk_cagri_yuksek": 1.5,
    "esk_cagri_orta": 0.6,
    "esk_cagri_standart": 0.2,
    "esk_cagri_dk": 30.0,
    # --- musteri onemi ve eforu
    "kademe_yuksek_saat": 5.0,  # aylik taban saat (musteri basina)
    "kademe_orta_saat": 3.0,
    "kademe_standart_saat": 1.5,
    "esik_yuksek": 85.0,  # final skor >= : yuksek temas
    "esik_orta": 70.0,  # final skor >= : orta temas, alti standart
    "sikayet_dk": 45.0,  # mesai ici kayit basina dakika
    "talep_dk": 30.0,
    "kayit_tam_payi": 0.07,  # sikayet / talebin TAM emegi gerektiren kismi (cogu kayit operasyonda kapanir)
    "insan_tavan_saat": 12.0,  # sikayet + talep kaynakli aylik saat tavani
    "alarm_dk": 2.0,
    "alarm_tavan_saat": 6.0,  # alarm kaynakli aylik saat tavani (otomatik alarm TAM emegiyle dogru orantili degil)
    "lokasyon_saat": 0.01,  # lokasyon basina aylik saat
    "servis_saat": 0.2,  # servis kategorisi basina aylik saat
    "karmasiklik_tavan": 4.0,
    "rapor_saat": 1.0,  # aylik rapor suresi: rapor birimi (cati + ayri raporlu istirak) basina saat
    "fatura_1m_saat": 0.5,  # fatura hacmi basamaklari (TL): aylik ek saat
    "fatura_2m_saat": 1.0,
    "fatura_4m_saat": 1.5,
    "fatura_8m_saat": 2.0,
    # --- iletisim kritikligi ve sektor (mesai ici iletisim yukunu carpar; sektor eskalasyon saatini de carpar)
    "kritik_carpan": 1.30,
    "yuksek_carpan": 1.15,
    "orta_carpan": 1.0,
    "standart_carpan": 0.9,
    "sektor_yuksek_carpan": 1.20,  # finans, sigorta, saglik, enerji, kamu: duzenleme + kesinti maliyeti + 7/24 beklentisi
    "sektor_orta_carpan": 1.10,  # iletisim, IT, lojistik
    "carpan_tavan": 1.6,
    "en_cok_tasima": 12.0,
}
SINIRLAR: dict[str, tuple[float, float]] = {
    "gunluk_saat": (4, 12), "idari_pay": (0, 0.8), "hedef_doluluk": (0.3, 1.0), "denge_bandi": (0.02, 0.5),
    "mesai_bas": (0, 23), "mesai_bit": (1, 24), "mesai_disi_carpan": (1, 4), "hafta_sonu_carpan": (1, 4),
    "esk_sikayet_olasilik": (0, 1), "esk_sikayet_dk": (0, 600), "esk_talep_olasilik": (0, 1), "esk_talep_dk": (0, 600),
    "esk_alarm_olasilik_kritik": (0, 1), "esk_alarm_olasilik_yuksek": (0, 1), "esk_alarm_olasilik_orta": (0, 1), "esk_alarm_olasilik_standart": (0, 1),
    "esk_alarm_dk": (0, 600), "esk_alarm_tavan_saat": (0, 80), "esk_cagri_kritik": (0, 100), "esk_cagri_yuksek": (0, 100),
    "esk_cagri_orta": (0, 100), "esk_cagri_standart": (0, 100), "esk_cagri_dk": (0, 600),
    "kademe_yuksek_saat": (0, 80), "kademe_orta_saat": (0, 80), "kademe_standart_saat": (0, 80), "esik_yuksek": (0, 100), "esik_orta": (0, 100),
    "sikayet_dk": (0, 600), "talep_dk": (0, 600), "kayit_tam_payi": (0, 1), "insan_tavan_saat": (0, 80), "alarm_dk": (0, 600),
    "alarm_tavan_saat": (0, 80), "lokasyon_saat": (0, 5), "servis_saat": (0, 10), "karmasiklik_tavan": (0, 80), "rapor_saat": (0, 40),
    "fatura_1m_saat": (0, 40), "fatura_2m_saat": (0, 40), "fatura_4m_saat": (0, 40), "fatura_8m_saat": (0, 40),
    "kritik_carpan": (0.5, 3), "yuksek_carpan": (0.5, 3), "orta_carpan": (0.5, 3), "standart_carpan": (0.5, 3),
    "sektor_yuksek_carpan": (0.5, 3), "sektor_orta_carpan": (0.5, 3), "carpan_tavan": (1, 5), "en_cok_tasima": (0, 50),
}  # fmt: skip
KRITIKLIK = ("kritik", "yuksek", "orta", "standart")
KAYIT_TURLERI = ("alarm", "sikayet", "talep")
ESK_KURALLARI = ("sikayet", "talep", "alarm", "cagri")
# Sektor (serbest metin, normalize) -> duyarlilik sinifi; ilk eslesen anahtar kelime kazanir. Bilinmeyen / bos sektor = standart.
SEKTOR_SINIFLARI = (
    ("yuksek", ("finans", "banka", "sigorta", "saglik", "hastane", "enerji", "kamu", "belediye", "bakanlik")),
    ("orta", ("iletisim", "telekom", "bilisim", "it", "lojistik", "kargo")),
)  # fmt: skip
FATURA_BASAMAKLARI = ((8_000_000, "fatura_8m_saat"), (4_000_000, "fatura_4m_saat"), (2_000_000, "fatura_2m_saat"), (1_000_000, "fatura_1m_saat"))


def parametreleri_coz(ham: dict[str, Any] | None) -> dict[str, float]:
    """Varsayilanlar + gecerli sayisal gecersiz kilmalar (bilinmeyen anahtar ve sinir disi deger yok sayilir)."""
    p = dict(VARSAYILAN)
    for anahtar, deger in (ham or {}).items():
        if anahtar not in p:
            continue
        try:
            sayi = float(str(deger).replace(",", "."))
        except (TypeError, ValueError):
            continue
        alt, ust = SINIRLAR[anahtar]
        if alt <= sayi <= ust:
            p[anahtar] = sayi
    if p["mesai_bit"] <= p["mesai_bas"]:  # tutarsiz mesai araligi: varsayilana don
        p["mesai_bas"], p["mesai_bit"] = VARSAYILAN["mesai_bas"], VARSAYILAN["mesai_bit"]
    return p


# --- saf hesap --------------------------------------------------------------------------------------------------------------------
def kademe(skor: float | None, p: dict[str, float]) -> str:
    """Final skor -> temas kademesi (musteri onemi). Skoru olmayan musteri 'orta' sayilir (ekranda skorsuz isaretlenir)."""
    if skor is None or skor <= 0:
        return "orta"
    return "yuksek" if skor >= p["esik_yuksek"] else "orta" if skor >= p["esik_orta"] else "standart"


def sektor_sinifi(sektor: object) -> str:
    """Serbest metin sektor -> 'yuksek' | 'orta' | 'standart' (anahtar kelime; Turkce harf / buyuk-kucuk farksiz)."""
    kelimeler = normal(sektor).split()
    for sinif, anahtarlar in SEKTOR_SINIFLARI:
        # 4+ harfli anahtar kelime sozcugun basinda aranir ("finansal", "saglikci"); kisa anahtar ("it") tam sozcuk olmali
        if any(k == w or (len(k) >= 4 and w.startswith(k)) for k in anahtarlar for w in kelimeler):
            return sinif
    return "standart"


def fatura_saati(fatura: float | None, p: dict[str, float]) -> float:
    """Fatura hacmi (TL) -> aylik ek saat (basamakli: 1 / 2 / 4 / 8 milyon). Fatura verisi yoksa 0."""
    if not fatura:
        return 0.0
    for esik, anahtar in FATURA_BASAMAKLARI:
        if fatura >= esik:
            return p[anahtar]
    return 0.0


def kritiklik(m: dict[str, Any]) -> tuple[str, list[str]]:
    """Musteri ile iletisimin kritiklik duzeyi ve nedenleri. Puan: segment SA / PA +1, kritik isaretli CI +1, erken uyari 'kritik' +2 /
    'yuksek' +1, fatura >= 4 milyon TL +1. >=3 kritik, 2 yuksek, 1 orta, 0 standart."""
    puan, nedenler = 0, []
    if (m.get("segment") or "").upper() in ("SA", "PA"):
        puan += 1
        nedenler.append(f"segment {m['segment']}")
    if m.get("kritik_ci"):
        puan += 1
        nedenler.append("kritik CI işaretli")
    uyari = m.get("uyari")
    if uyari in ("kritik", "yuksek"):
        puan += 2 if uyari == "kritik" else 1
        nedenler.append(f"erken uyarı {uyari}")
    if (m.get("fatura") or 0) >= 4_000_000:
        puan += 1
        nedenler.append("fatura ≥ 4 milyon TL")
    return ("kritik" if puan >= 3 else "yuksek" if puan == 2 else "orta" if puan == 1 else "standart"), nedenler


def eskalasyon(m: dict[str, Any], p: dict[str, float], ay: float, kr: str, sektor_c: float) -> tuple[dict[str, float], dict[str, float]]:
    """ESKALASYON KURAL SETI: mesai disi acilan kayitlardan ve musteri kritikliginden TAM'in aylik aranma / eskalasyon beklentisi.
    Donus: ({kural: saat}, {kural: adet}); kurallar sikayet | talep | alarm | cagri.
      sikayet / talep : mesai disi kayit / ay x olasilik x sure; alarm : mesai disi alarm / ay x kritiklige gore olasilik x sure (tavanli);
      cagri           : kritiklige gore aylik arama / eskalasyon beklentisi x sure (kayit olmasa da musteri TAM'a ulasabilir).
    Hafta sonu payi `hafta_sonu_carpan` ile agirlanir; sektor duyarliligi saati carpar (adet carpilmaz)."""
    dis, hs = {}, {}
    for t in KAYIT_TURLERI:
        oran = min(1.0, max(0.0, m.get(f"mesai_disi_{t}") or 0.0))
        dis[t] = (m.get(t) or 0) * oran / ay  # aylik mesai disi kayit adedi
        hs[t] = 1 + (p["hafta_sonu_carpan"] - 1) * min(1.0, max(0.0, m.get(f"hafta_sonu_{t}") or 0.0))
    adet = {
        "sikayet": dis["sikayet"] * p["esk_sikayet_olasilik"],
        "talep": dis["talep"] * p["esk_talep_olasilik"],
        "alarm": dis["alarm"] * p[f"esk_alarm_olasilik_{kr}"],
        "cagri": p[f"esk_cagri_{kr}"],
    }
    sure = {"sikayet": p["esk_sikayet_dk"], "talep": p["esk_talep_dk"], "alarm": p["esk_alarm_dk"], "cagri": p["esk_cagri_dk"]}
    saat = {t: adet[t] * sure[t] / 60 * hs.get(t, 1.0) for t in ESK_KURALLARI}
    saat["alarm"] = min(p["esk_alarm_tavan_saat"], saat["alarm"])
    return {t: v * sektor_c for t, v in saat.items()}, adet


def musteri_saati(m: dict[str, Any], p: dict[str, float], gecen_ay: float) -> dict[str, Any]:
    """Bir musterinin AYLIK efor saati ve bilesenleri.
    m: skor, sikayet, talep, alarm (yil basindan beri adet), lokasyon, servis (adet), rapor_birimi (adet), fatura (TL), sektor_sinifi,
    kritiklik, mesai_disi_<tur> (0-1: kayitlarin mesai disi acilan orani) ve hafta_sonu_<tur> (mesai disinin hafta sonuna dusen payi).
    MESAI ICI kayitlar normal efora girer (iletisim yuku = taban + sikayet/talep + alarm; sektor x kritiklik carpaniyla artar); MESAI DISI
    kayitlar eskalasyon kural setiyle (eskalasyon()) saate cevrilir. Fatura, karmasiklik ve rapor yapisaldir (carpanlanmaz).
    saat = mesai ici + mesai disi (gercek saat); yuk = mesai ici + mesai disi x mesai_disi_carpan (TAM doluluguna giren)."""
    k = kademe(m.get("skor"), p)
    kr = m.get("kritiklik") if m.get("kritiklik") in KRITIKLIK else "standart"
    sk = m.get("sektor_sinifi") or "standart"
    ay = max(gecen_ay, 1.0)
    ici = {t: (m.get(t) or 0) * (1 - min(1.0, max(0.0, m.get(f"mesai_disi_{t}") or 0.0))) for t in KAYIT_TURLERI}  # mesai ici kayit adedi
    taban = p[f"kademe_{k}_saat"]
    insan = min(p["insan_tavan_saat"], (ici["sikayet"] * p["sikayet_dk"] + ici["talep"] * p["talep_dk"]) * p["kayit_tam_payi"] / 60 / ay)
    alarm = min(p["alarm_tavan_saat"], ici["alarm"] / ay * p["alarm_dk"] / 60)
    karmasiklik = min(p["karmasiklik_tavan"], (m.get("lokasyon") or 0) * p["lokasyon_saat"] + (m.get("servis") or 0) * p["servis_saat"])
    rapor = p["rapor_saat"] * (m.get("rapor_birimi") or 0)
    fatura = fatura_saati(m.get("fatura"), p)
    sektor_c = p.get(f"sektor_{sk}_carpan", 1.0)
    carpan = min(p["carpan_tavan"], sektor_c * p[f"{kr}_carpan"])
    esk_saat, esk_adet = eskalasyon(m, p, ay, kr, sektor_c)
    iletisim = taban + insan + alarm
    mesai_ici = iletisim * carpan + fatura + karmasiklik + rapor
    mesai_disi = sum(esk_saat.values())
    saat = mesai_ici + mesai_disi
    parcalar = {
        "taban": taban, "fatura": fatura, "insan": insan, "alarm": alarm, "karmasiklik": karmasiklik, "rapor": rapor,
        "eskalasyon": mesai_disi, "carpan_etkisi": iletisim * (carpan - 1),
    }  # fmt: skip
    return {
        "kademe": k, "kritiklik": kr, "sektor_sinifi": sk, "carpan": round(carpan, 3), "saat": round(saat, 2),
        "mesai_ici": round(mesai_ici, 2), "mesai_disi": round(mesai_disi, 2), "yuk": round(mesai_ici + mesai_disi * p["mesai_disi_carpan"], 2),
        "mesai_disi_oran": round(mesai_disi / saat, 3) if saat else 0.0, "esk_adet": round(sum(esk_adet.values()), 3),
        "esk_kural_saat": {t: round(v, 3) for t, v in esk_saat.items()}, "esk_kural_adet": {t: round(v, 3) for t, v in esk_adet.items()},
        **{a: round(v, 2) for a, v in parcalar.items()},
    }  # fmt: skip


def istatistik(degerler: list[float], bant: float) -> dict[str, Any]:
    """Dagilimin dengesi: ortalama, degisim katsayisi, en cok/en az orani, Gini, ortalamanin +-bant'inda kalan adet."""
    if not degerler:
        return {"adet": 0, "ort": 0.0, "cv": 0.0, "en_az": 0.0, "en_cok": 0.0, "oran": 0.0, "gini": 0.0, "bant_ici": 0}
    ort = statistics.fmean(degerler)
    sirali = sorted(degerler)
    n = len(sirali)
    toplam = sum(sirali)
    gini = sum((2 * i - n + 1) * v for i, v in enumerate(sirali)) / (n * toplam) if toplam > 0 else 0.0
    return {
        "adet": n, "ort": round(ort, 3), "cv": round(statistics.pstdev(degerler) / ort, 4) if ort else 0.0,
        "en_az": round(sirali[0], 3), "en_cok": round(sirali[-1], 3), "oran": round(sirali[-1] / sirali[0], 2) if sirali[0] > 0 else 0.0,
        "gini": round(gini, 4), "bant_ici": sum(1 for d in degerler if ort and abs(d / ort - 1) <= bant + 1e-9),
    }  # fmt: skip


def _sapma(yuk: dict[int, float], kap: dict[int, float], hedef: float) -> float:
    """Adil paydan sapmalarin kareleri toplami (saat): adil pay = ekip doluluk orani x kapasite."""
    return sum((yuk[t] - hedef * kap[t]) ** 2 for t in kap)


def dengele(
    tamlar: dict[int, float], musteriler: dict[int, tuple[int | None, float]], bant: float, en_cok: int
) -> tuple[list[dict[str, Any]], dict[int, float]]:
    """En az tasimayla dengeleme. tamlar: {tam: kapasite saat}; musteriler: {musteri: (sahip tam, yuk saat)}.
    Her adimda adil paydan sapmayi en cok azaltan TEK tasi ya da TAKAS secilir (bir musteri en cok bir kez hareket eder); tum TAM'lar bantta
    ya da iyilesme kalmayana / en_cok'a ulasana kadar surer. Donus: (oneriler, son yukler)."""
    kap = {t: k for t, k in tamlar.items() if k > 0}
    sahip = {m: s for m, (s, _) in musteriler.items() if s in kap}
    saat = {m: h for m, (_, h) in musteriler.items()}
    yuk = dict.fromkeys(kap, 0.0)
    for m, s in sahip.items():
        yuk[s] += saat[m]
    toplam_kap = sum(kap.values())
    hedef = sum(yuk.values()) / toplam_kap if toplam_kap else 0.0
    tasinan_set: set[int] = set()
    oneriler: list[dict[str, Any]] = []

    def bantta() -> bool:
        return all(abs(yuk[t] / kap[t] / hedef - 1) <= bant for t in kap) if hedef else True

    while len(oneriler) < en_cok and not bantta():
        simdiki = _sapma(yuk, kap, hedef)
        en_iyi: tuple[float, tuple] | None = None
        bagli = defaultdict(list)
        for m, s in sahip.items():
            if m not in tasinan_set:
                bagli[s].append(m)
        for kaynak, liste in bagli.items():
            for hedef_tam in kap:
                if hedef_tam == kaynak:
                    continue
                for m in liste:  # tek tasi
                    yeni = _sapma({**yuk, kaynak: yuk[kaynak] - saat[m], hedef_tam: yuk[hedef_tam] + saat[m]}, kap, hedef)
                    if en_iyi is None or yeni < en_iyi[0]:
                        en_iyi = (yeni, ("tasi", m, kaynak, hedef_tam, None))
                for m in liste:  # takas
                    for n in bagli.get(hedef_tam, []):
                        fark = saat[m] - saat[n]
                        yeni = _sapma({**yuk, kaynak: yuk[kaynak] - fark, hedef_tam: yuk[hedef_tam] + fark}, kap, hedef)
                        if en_iyi is None or yeni < en_iyi[0]:
                            en_iyi = (yeni, ("takas", m, kaynak, hedef_tam, n))
        if en_iyi is None or en_iyi[0] >= simdiki - 1e-6:
            break
        _, (tur, m, kaynak, hedef_tam, n) = en_iyi
        once = {kaynak: yuk[kaynak] / kap[kaynak], hedef_tam: yuk[hedef_tam] / kap[hedef_tam]}
        sahip[m] = hedef_tam
        yuk[kaynak] -= saat[m]
        yuk[hedef_tam] += saat[m]
        tasinan_set.add(m)
        if n is not None:
            sahip[n] = kaynak
            yuk[hedef_tam] -= saat[n]
            yuk[kaynak] += saat[n]
            tasinan_set.add(n)
        oneriler.append({"tur": tur, "musteri_id": m, "kimden": kaynak, "kime": hedef_tam, "karsi_musteri_id": n,
                         "once": {t: round(v, 3) for t, v in once.items()},
                         "sonra": {t: round(yuk[t] / kap[t], 3) for t in once}})  # fmt: skip
    return oneriler, yuk


def sifirdan_dagit(
    tamlar: dict[int, float], musteriler: dict[int, tuple[int | None, float]]
) -> tuple[dict[int, float], dict[int, int]]:
    """Referans: kimseyi mevcut sahibine bagli kalmadan, en uzun is once (LPT) kapasiteye oranla en az dolu TAM'a atar.
    Gercekte uygulanmaz (cok musteri el degistirir); 'kuramsal en iyi denge' olarak gosterilir. Donus: ({tam: yuk}, {musteri: tam})."""
    kap = {t: k for t, k in tamlar.items() if k > 0}
    yuk = dict.fromkeys(kap, 0.0)
    atama: dict[int, int] = {}
    for m, (_, h) in sorted(musteriler.items(), key=lambda kv: -kv[1][1]):
        t = min(kap, key=lambda x: (yuk[x] + h) / kap[x])
        yuk[t] += h
        atama[m] = t
    return yuk, atama


def _dolulukler(yuk: dict[int, float], kapasite: dict[int, float]) -> list[float]:
    return [yuk[t] / kapasite[t] for t in kapasite if kapasite[t] > 0]


def durum(doluluk: float, p: dict[str, float]) -> str:
    """asiri (>%100) | yuksek (> hedef) | dengeli (hedefin 20 puan altina kadar) | dusuk (bos kapasite var)."""
    if doluluk > 1.0:
        return "asiri"
    if doluluk > p["hedef_doluluk"]:
        return "yuksek"
    return "dengeli" if doluluk >= p["hedef_doluluk"] - 0.2 - 1e-9 else "dusuk"


def zaman_sinifi(dow_utc: int, saat_utc: int, p: dict[str, float]) -> str:
    """UTC (haftanin gunu 0=Pazar, saat) -> Turkiye saatinde (UTC+3) 'mesai' | 'aksam' (hafta ici mesai disi) | 'hafta_sonu'."""
    saat = saat_utc + 3
    dow = dow_utc
    if saat >= 24:
        saat -= 24
        dow = (dow + 1) % 7
    if dow in (0, 6):
        return "hafta_sonu"
    return "mesai" if p["mesai_bas"] <= saat < p["mesai_bit"] else "aksam"


def mesai_disi_mi(dow_utc: int, saat_utc: int, p: dict[str, float]) -> bool:
    return zaman_sinifi(dow_utc, saat_utc, p) != "mesai"


# --- canli veri ------------------------------------------------------------------------------------------------------------------
_KOVA_KILIDI = threading.Lock()
_kova_onbellek: tuple[tuple, float, dict[int, dict[str, dict[tuple[int, int], int]]]] | None = None
KOVA_ONBELLEK_SN = 600  # kayit acilis saatlerinin dagilimi yavas sorgulanir (~2 sn); 10 dk yeterince taze


def onbellek_temizle() -> None:
    global _kova_onbellek
    with _KOVA_KILIDI:
        _kova_onbellek = None


def _cati_haritasi(db: Session) -> dict[int, int]:
    """{musteri: cati musteri}: istirak kendi catisina, cati kendine."""
    return {i: (ust or i) for i, ust in db.execute(select(Customer.id, Customer.parent_id))}


def kayit_saat_kovalari(db: Session, yil: int) -> dict[int, dict[str, dict[tuple[int, int], int]]]:
    """{cati: {'alarm' | 'sikayet' | 'talep': {(haftanin gunu, saat) UTC: adet}}} - bu yil acilan kayitlar. SQL tarafinda (musteri, tur, gun,
    saat) gruplanir (en cok 168 kova); mesai tanimi parametre oldugu icin siniflama istek aninda yapilir."""
    global _kova_onbellek
    iz = (str(db.get_bind().url), db.scalar(select(func.max(OnedeskRecord.id))), db.scalar(select(func.count(OnedeskRecord.id))), yil)
    with _KOVA_KILIDI:
        if _kova_onbellek is not None and _kova_onbellek[0] == iz and time.monotonic() - _kova_onbellek[1] < KOVA_ONBELLEK_SN:
            return _kova_onbellek[2]
    bas = datetime(yil, 1, 1, tzinfo=TR).astimezone(UTC)
    dow, saat = extract("dow", OnedeskRecord.opened_at), extract("hour", OnedeskRecord.opened_at)
    sorgu = (
        select(OnedeskRecord.customer_id, OnedeskRecord.kind, dow, saat, func.count())
        .where(OnedeskRecord.customer_id.is_not(None), OnedeskRecord.kind.in_(KAYIT_TURLERI), OnedeskRecord.opened_at >= bas)
        .group_by(OnedeskRecord.customer_id, OnedeskRecord.kind, dow, saat)
    )
    cati = _cati_haritasi(db)
    sonuc: dict[int, dict[str, dict[tuple[int, int], int]]] = defaultdict(lambda: {t: defaultdict(int) for t in KAYIT_TURLERI})
    for cid, tur, d, h, n in db.execute(sorgu):
        if cid in cati:
            sonuc[cati[cid]][tur][(int(d), int(h))] += int(n)
    with _KOVA_KILIDI:
        _kova_onbellek = (iz, time.monotonic(), dict(sonuc))
    return dict(sonuc)


def kayit_paylari(
    kovalar: dict[int, dict[str, dict[tuple[int, int], int]]], p: dict[str, float]
) -> tuple[dict[int, dict[str, tuple[float, float]]], dict[str, tuple[float, float]]]:
    """Kayit saatlerinden pay: ({cati: {tur: (mesai disi orani, mesai disinin hafta sonu payi)}}, {tur: ayni, tum ekip}). Kaydi olmayan
    cati / tur icin anahtar yok; ekip ortalamasi o musteriler icin yedek olarak kullanilir."""
    musteri: dict[int, dict[str, tuple[float, float]]] = {}
    ekip: dict[str, list[float]] = {t: [0, 0, 0] for t in KAYIT_TURLERI}  # toplam, mesai disi, hafta sonu
    for cati, turler in kovalar.items():
        satir = {}
        for tur, kova in turler.items():
            toplam = sum(kova.values())
            if not toplam:
                continue
            disi = hafta_sonu = 0
            for (d, h), n in kova.items():
                s = zaman_sinifi(d, h, p)
                if s != "mesai":
                    disi += n
                    hafta_sonu += n if s == "hafta_sonu" else 0
            satir[tur] = (disi / toplam, hafta_sonu / disi if disi else 0.0)
            ekip[tur][0] += toplam
            ekip[tur][1] += disi
            ekip[tur][2] += hafta_sonu
        musteri[cati] = satir
    return musteri, {t: (v[1] / v[0], v[2] / v[1] if v[1] else 0.0) for t, v in ekip.items() if v[0]}


def _musteri_girdileri(db: Session, p: dict[str, float], yil: int) -> list[dict[str, Any]]:
    """Cati musteriler: skor, sahip, sektor, (cati + istirakler) toplam sayaclari, fatura, kritik CI, erken uyari seviyesi, rapor birimi sayisi
    ve mesai disi kayit paylari. Sayaclar gunluk isci ozetinden (util_source_summary); diger kaynaklar yalniz okunur."""
    ozet = gunluk.ozetler(db)
    istirakler: dict[int, list[Customer]] = defaultdict(list)
    for c in db.scalars(select(Customer).where(Customer.parent_id.is_not(None))):
        istirakler[c.parent_id].append(c)  # type: ignore[index]
    cati = _cati_haritasi(db)
    fatura: dict[int, float] = defaultdict(float)
    for cid, ozet_json in db.execute(select(UrunTutarOzet.customer_id, UrunTutarOzet.summary)):
        if cid in cati and isinstance(ozet_json, dict):
            fatura[cati[cid]] += float(ozet_json.get("fatura_bedeli") or 0)
    kritik_ci = {cati[cid] for (cid,) in db.execute(select(CustomerCiFlag.customer_id).where(CustomerCiFlag.critical.is_(True))) if cid in cati}
    uyari = erken_uyari.tumu(db)
    paylar, ekip_payi = kayit_paylari(kayit_saat_kovalari(db, yil), p)
    satirlar = []
    for c in servis.cati_musteriler(db):
        iler = istirakler.get(c.id, [])
        servisler = gunluk.grup_birlesimi(ozet, c, iler, "servisler") or []
        m = {
            "id": c.id, "ad": c.name, "segment": c.segment or "", "sektor": (c.sector or "").strip(), "sahip": c.owner_id, "skor": c.score or None,
            "alarm": gunluk.grup_toplami(ozet, c, iler, "alarm") or 0, "sikayet": gunluk.grup_toplami(ozet, c, iler, "sikayet") or 0,
            "talep": gunluk.grup_toplami(ozet, c, iler, "talep") or 0, "lokasyon": gunluk.grup_toplami(ozet, c, iler, "lokasyon") or 0,
            "servis": len(servisler), "rapor_birimi": sum(1 for x in [c, *iler] if rapor_bekleniyor_mu(x)), "istirak": len(iler),
            "fatura": fatura.get(c.id) or None, "kritik_ci": c.id in kritik_ci, "uyari": (uyari.get(c.id) or {}).get("seviye"),
            "kayit_saati": bool(paylar.get(c.id)),
        }  # fmt: skip
        for t in KAYIT_TURLERI:
            oran, hs = paylar.get(c.id, {}).get(t) or ekip_payi.get(t, (0.0, 0.0))  # kaydi olmayan tur: ekip ortalamasi
            m[f"mesai_disi_{t}"], m[f"hafta_sonu_{t}"] = oran, hs
        m["sektor_sinifi"] = sektor_sinifi(m["sektor"])
        m["kritiklik"], m["kritiklik_nedenleri"] = kritiklik(m)
        satirlar.append(m)
    return satirlar


def _gecen_ay(bugun: date) -> float:
    return max(1.0, (bugun - date(bugun.year, 1, 1)).days / 30.4)


def tam_personeli(db: Session) -> list[AppUser]:
    """Puanlamaya giren TAM personeli (skor agaciyla ayni kume)."""
    disi = set(db.scalars(select(ScoringExclusion.user_id)))
    return [u for u in servis._tam_personel(db) if u.id not in disi]


def efor_listesi(db: Session, p: dict[str, float], bugun: date) -> list[dict[str, Any]]:
    """Cati musteriler + aylik efor saati (m["efor"]). Sayaclar yil basindan beri; gecen ay sayisiyla aylik ortalamaya cevrilir."""
    musteriler = _musteri_girdileri(db, p, bugun.year)
    gecen_ay = _gecen_ay(bugun)
    for m in musteriler:
        m["efor"] = musteri_saati(m, p, gecen_ay)
    return musteriler


def bugun_tr() -> date:
    return datetime.now(TR).date()


def kural_seti(musteriler: list[dict[str, Any]], p: dict[str, float], ay: float) -> list[dict[str, Any]]:
    """Eskalasyon kural setinin ekip toplami: her kural icin parametreler, mesai disi kayit (aylik) ve beklenen eskalasyon adedi / saati."""
    olasilik = {
        "sikayet": p["esk_sikayet_olasilik"], "talep": p["esk_talep_olasilik"],
        "alarm": {k: p[f"esk_alarm_olasilik_{k}"] for k in KRITIKLIK}, "cagri": {k: p[f"esk_cagri_{k}"] for k in KRITIKLIK},
    }  # fmt: skip
    sure = {"sikayet": p["esk_sikayet_dk"], "talep": p["esk_talep_dk"], "alarm": p["esk_alarm_dk"], "cagri": p["esk_cagri_dk"]}
    sonuc = []
    for kural in ESK_KURALLARI:
        kayit = sum((m.get(kural) or 0) * (m.get(f"mesai_disi_{kural}") or 0) / ay for m in musteriler) if kural in KAYIT_TURLERI else None
        sonuc.append({
            "kural": kural, "olasilik": olasilik[kural], "sure_dk": sure[kural],
            "mesai_disi_kayit": round(kayit, 1) if kayit is not None else None,
            "adet": round(sum(m["efor"]["esk_kural_adet"][kural] for m in musteriler), 1),
            "saat": round(sum(m["efor"]["esk_kural_saat"][kural] for m in musteriler), 1),
        })  # fmt: skip
    return sonuc


def hesapla(db: Session, ham_parametreler: dict[str, Any] | None = None, bugun: date | None = None) -> dict[str, Any]:
    """Kapasite modelinin tum sonucu (hicbir sey yazilmaz). bugun: testler icin."""
    p = parametreleri_coz(ham_parametreler)
    bugun = bugun or bugun_tr()
    ay_bas, ay_son = bugun.replace(day=1), bugun.replace(day=monthrange(bugun.year, bugun.month)[1])

    tamlar = tam_personeli(db)
    musteriler = efor_listesi(db, p, bugun)
    tam_idler = {u.id for u in tamlar}

    kapasite: dict[int, float] = {}
    gun_bilgisi: dict[int, dict[str, float]] = {}
    for u in tamlar:
        g = calisilabilir_gun(u.username, ay_bas, ay_son)
        gun_bilgisi[u.id] = g
        kapasite[u.id] = round(g["calisilabilir"] * p["gunluk_saat"] * (1 - p["idari_pay"]), 2)

    yuk: dict[int, float] = dict.fromkeys(tam_idler, 0.0)
    saat: dict[int, float] = dict.fromkeys(tam_idler, 0.0)
    mesai_disi: dict[int, float] = dict.fromkeys(tam_idler, 0.0)
    esk_adet: dict[int, float] = dict.fromkeys(tam_idler, 0.0)
    atanan: dict[int, list[dict[str, Any]]] = defaultdict(list)
    atanmamis = []
    for m in musteriler:
        if m["sahip"] in tam_idler:
            e = m["efor"]
            yuk[m["sahip"]] += e["yuk"]
            saat[m["sahip"]] += e["saat"]
            mesai_disi[m["sahip"]] += e["mesai_disi"]
            esk_adet[m["sahip"]] += e["esk_adet"]
            atanan[m["sahip"]].append(m)
        else:
            atanmamis.append(m)

    ekip_yuk, ekip_kap = sum(yuk.values()), sum(kapasite.values())
    ekip_doluluk = ekip_yuk / ekip_kap if ekip_kap else 0.0
    satirlar = []
    for u in tamlar:
        ms = atanan.get(u.id, [])
        doluluk = yuk[u.id] / kapasite[u.id] if kapasite[u.id] else 0.0
        skorlar = [m["skor"] for m in ms if m["skor"]]
        satirlar.append({
            "id": u.id, "ad": u.display_name or u.username, "musteri": len(ms), "saat": round(saat[u.id], 1), "yuk": round(yuk[u.id], 1),
            "mesai_disi": round(mesai_disi[u.id], 1), "mesai_disi_haftalik": round(mesai_disi[u.id] * 7 / monthrange(bugun.year, bugun.month)[1], 1),
            "esk_adet": round(esk_adet[u.id], 1), "mesai_disi_pay": round(mesai_disi[u.id] / saat[u.id], 3) if saat[u.id] else 0.0,
            "is_gunu": gun_bilgisi[u.id]["is_gunu"], "calisilabilir_gun": gun_bilgisi[u.id]["calisilabilir"],
            "kapasite": kapasite[u.id], "doluluk": round(doluluk, 3), "ekibe_gore": round(doluluk / ekip_doluluk - 1, 3) if ekip_doluluk else 0.0,
            "durum": durum(doluluk, p), "bant_ici": bool(ekip_doluluk and abs(doluluk / ekip_doluluk - 1) <= p["denge_bandi"] + 1e-9),
            "kademeler": {k: sum(1 for m in ms if m["efor"]["kademe"] == k) for k in ("yuksek", "orta", "standart")},
            "kritiklikler": {k: sum(1 for m in ms if m["efor"]["kritiklik"] == k) for k in KRITIKLIK},
            "mevcut_toplam_puan": round(sum(skorlar), 1), "mevcut_agirlik": round(sum(skorlar) / len(ms), 1) if ms else None,
        })  # fmt: skip
    satirlar.sort(key=lambda s: -s["doluluk"])

    # dengeleme onerisi (en az tasima) + referans (sifirdan); yuk = mesai disi agirlikli saat
    girdi = {m["id"]: (m["sahip"], m["efor"]["yuk"]) for m in musteriler if m["sahip"] in tam_idler}
    oneriler_ham, son_yuk = dengele(kapasite, girdi, p["denge_bandi"], int(p["en_cok_tasima"]))
    sifir_yuk, sifir_atama = sifirdan_dagit(kapasite, girdi)
    ad = {m["id"]: m for m in musteriler}
    tam_ad = {u.id: u.display_name or u.username for u in tamlar}
    oneriler = []
    for o in oneriler_ham:
        m = ad[o["musteri_id"]]
        n = ad.get(o["karsi_musteri_id"]) if o["karsi_musteri_id"] else None
        oneriler.append({
            "tur": o["tur"], "musteri": m["ad"], "musteri_id": m["id"], "segment": m["segment"], "saat": m["efor"]["yuk"],
            "kimden": tam_ad[o["kimden"]], "kime": tam_ad[o["kime"]],
            "karsi_musteri": n["ad"] if n else None, "karsi_saat": n["efor"]["yuk"] if n else None,
            "once": {tam_ad[t]: v for t, v in o["once"].items()}, "sonra": {tam_ad[t]: v for t, v in o["sonra"].items()},
        })  # fmt: skip
    sonra_satir = {t: son_yuk.get(t, 0.0) / kapasite[t] for t in kapasite if kapasite[t] > 0}
    tasinan_sifir = sum(1 for mid, t in sifir_atama.items() if girdi[mid][0] != t)
    liste = [
        {
            "id": m["id"], "ad": m["ad"], "segment": m["segment"], "sektor": m["sektor"], "tam": tam_ad.get(m["sahip"]), "skor": m["skor"],
            "fatura_tl": m["fatura"], "uyari": m["uyari"], "kritik_ci": m["kritik_ci"], "kritiklik_nedenleri": m["kritiklik_nedenleri"],
            "rapor_birimi": m["rapor_birimi"], **m["efor"],
        }
        for m in sorted(musteriler, key=lambda x: -x["efor"]["yuk"])
    ]
    toplam_saat = sum(saat.values())
    return {
        "donem": {"yil": bugun.year, "ay": bugun.month, "gecen_ay": round(_gecen_ay(bugun), 1), "tarih": bugun.isoformat()},
        "parametreler": p,
        "ozet": {
            "tam": len(tamlar), "musteri": len(musteriler), "atanmamis": len(atanmamis), "skorsuz": sum(1 for m in musteriler if not m["skor"]),
            "toplam_saat": round(ekip_yuk, 1), "toplam_kapasite": round(ekip_kap, 1), "ekip_doluluk": round(ekip_doluluk, 3),
            "gercek_saat": round(toplam_saat, 1), "mesai_disi_saat": round(sum(mesai_disi.values()), 1),
            "mesai_disi_pay": round(sum(mesai_disi.values()) / toplam_saat, 3) if toplam_saat else 0.0,
            "esk_adet": round(sum(esk_adet.values()), 1),
            "durumlar": {d: sum(1 for s in satirlar if s["durum"] == d) for d in ("asiri", "yuksek", "dengeli", "dusuk")},
        },
        "tamlar": satirlar,
        "denge": {
            "once": istatistik(_dolulukler(yuk, kapasite), p["denge_bandi"]),
            "sonra": istatistik(list(sonra_satir.values()), p["denge_bandi"]),
            "sifirdan": {**istatistik(_dolulukler(sifir_yuk, kapasite), p["denge_bandi"]), "tasinan": tasinan_sifir},
            "tasinan": len({o["musteri_id"] for o in oneriler} | {o["karsi_musteri_id"] for o in oneriler_ham if o["karsi_musteri_id"]}),
        },
        "oneriler": oneriler,
        "sonra": [{"ad": tam_ad[t], "doluluk": round(v, 3)} for t, v in sorted(sonra_satir.items(), key=lambda kv: -kv[1])],
        "kural_seti": kural_seti(musteriler, p, _gecen_ay(bugun)),
        "musteriler": liste,
        "en_yuksek_efor": liste[:10],
        "kademe_ozeti": {k: sum(1 for m in musteriler if m["efor"]["kademe"] == k) for k in ("yuksek", "orta", "standart")},
        "kritiklik_ozeti": {k: sum(1 for m in musteriler if m["efor"]["kritiklik"] == k) for k in KRITIKLIK},
        "sektor_ozeti": {k: sum(1 for m in musteriler if m["efor"]["sektor_sinifi"] == k) for k in ("yuksek", "orta", "standart")},
        "veri_kapsami": {
            "musteri": len(musteriler), "fatura": sum(1 for m in musteriler if m["fatura"]), "sektor_bos": sum(1 for m in musteriler if not m["sektor"]),
            "kritik_ci": sum(1 for m in musteriler if m["kritik_ci"]), "erken_uyari": sum(1 for m in musteriler if m["uyari"]),
            "kayit_saati": sum(1 for m in musteriler if m["kayit_saati"]),
        },
    }

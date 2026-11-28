# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""Kapasite (efor) modeli - DEMO (2026-11-28 kullanici: "onerilen modeli mevcut panel verisiyle kur, butonla demo yapalim").

Sektor taramasinin ozeti (CSM / TAM kapasite planlamasi):
  * oran ("TAM basina X musteri") yerine SAAT: musteri basina aylik efor saati, TAM basina kullanilabilir saat
  * ONEM (kademe) ile EFOR ayri: kademe mevcut final skordan gelir; efor kademe tabani + canli veriden degisken kisim
  * kapasite = calisilabilir gun x gunluk saat x (1 - idari pay); doluluk = yuk / kapasite; hedef ~%80
  * denge: her TAM'in doluluk orani ekip ortalamasinin +-%10'unda; dagitim EN AZ TASIMAYLA (acgozlu tasi / takas)

Varsayilan parametreler KALIBRE EDILMEMISTIR (planlama varsayimi): ekibin zaman olcumuyle ayarlanana kadar sonuc YON gosterir. Ekranda
parametreler gorunur ve denenebilir; hicbir sey KAYDEDILMEZ - panelin skoru, atamalari ve ayarlari degismez, hesap her istekte canli veriden
yapilir. Mevcut skor ve ozet tablolari (util_source_summary, customer.score) yalniz okunur.
"""

from __future__ import annotations

import statistics
from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AppUser, Customer, ScoringExclusion
from app.musteri.servis import rapor_bekleniyor_mu
from app.skor import gunluk, servis
from app.skor.gunluk import TR
from app.takvim.servis import calisilabilir_gun

VARSAYILAN: dict[str, float] = {
    "gunluk_saat": 8.0,  # bir calisma gunu
    "idari_pay": 0.30,  # ic toplanti, rapor, idari is (sektor: %30-50; alt uc)
    "hedef_doluluk": 0.80,  # kuyruk kurami: ~%80 ustunde bekleme hizla artar
    "denge_bandi": 0.10,  # ekip ortalama doluluguna gore +-
    "kademe_yuksek_saat": 6.0,  # aylik taban saat (musteri basina)
    "kademe_orta_saat": 4.0,
    "kademe_standart_saat": 2.0,
    "esik_yuksek": 85.0,  # final skor >= : yuksek temas
    "esik_orta": 70.0,  # final skor >= : orta temas, alti standart
    "sikayet_dk": 45.0,  # kayit basina dakika
    "talep_dk": 30.0,
    "kayit_tam_payi": 0.10,  # sikayet / talebin TAM emegi gerektiren kismi (cogu kayit operasyonda kapanir)
    "insan_tavan_saat": 12.0,  # sikayet + talep kaynakli aylik saat tavani
    "alarm_dk": 2.0,
    "alarm_tavan_saat": 6.0,  # alarm kaynakli aylik saat tavani (otomatik alarm TAM emegiyle dogru orantili degil)
    "lokasyon_saat": 0.01,  # lokasyon basina aylik saat
    "servis_saat": 0.2,  # servis kategorisi basina aylik saat
    "karmasiklik_tavan": 4.0,
    "rapor_saat": 1.0,  # aylik rapor hazirlama (raporu beklenen musteri)
    "en_cok_tasima": 12.0,
}
SINIRLAR: dict[str, tuple[float, float]] = {
    "gunluk_saat": (4, 12), "idari_pay": (0, 0.8), "hedef_doluluk": (0.3, 1.0), "denge_bandi": (0.02, 0.5),
    "kademe_yuksek_saat": (0, 80), "kademe_orta_saat": (0, 80), "kademe_standart_saat": (0, 80), "esik_yuksek": (0, 100), "esik_orta": (0, 100),
    "sikayet_dk": (0, 600), "talep_dk": (0, 600), "kayit_tam_payi": (0, 1), "insan_tavan_saat": (0, 80), "alarm_dk": (0, 600), "alarm_tavan_saat": (0, 80), "lokasyon_saat": (0, 5),
    "servis_saat": (0, 10), "karmasiklik_tavan": (0, 80), "rapor_saat": (0, 40), "en_cok_tasima": (0, 50),
}  # fmt: skip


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
    return p


# --- saf hesap --------------------------------------------------------------------------------------------------------------------
def kademe(skor: float | None, p: dict[str, float]) -> str:
    """Final skor -> temas kademesi. Skoru olmayan musteri 'orta' sayilir (ekranda skorsuz isaretlenir)."""
    if skor is None or skor <= 0:
        return "orta"
    return (
        "yuksek"
        if skor >= p["esik_yuksek"]
        else "orta"
        if skor >= p["esik_orta"]
        else "standart"
    )


def musteri_saati(
    m: dict[str, Any], p: dict[str, float], gecen_ay: float
) -> dict[str, Any]:
    """Bir musterinin AYLIK efor saati ve bilesenleri. m: skor, sikayet, talep, alarm, lokasyon, servis (adet), rapor (bool).
    Sayaclar yil basindan beri (acik + kapanan); aylik ortalamaya gecen ay sayisiyla bolunerek cevrilir."""
    k = kademe(m.get("skor"), p)
    taban = p[f"kademe_{k}_saat"]
    ay = max(gecen_ay, 1.0)
    insan = min(
        p["insan_tavan_saat"],
        (
            (m.get("sikayet") or 0) * p["sikayet_dk"]
            + (m.get("talep") or 0) * p["talep_dk"]
        )
        * p["kayit_tam_payi"]
        / 60
        / ay,
    )
    alarm = min(p["alarm_tavan_saat"], (m.get("alarm") or 0) / ay * p["alarm_dk"] / 60)
    karmasiklik = min(
        p["karmasiklik_tavan"],
        (m.get("lokasyon") or 0) * p["lokasyon_saat"]
        + (m.get("servis") or 0) * p["servis_saat"],
    )
    rapor = p["rapor_saat"] if m.get("rapor") else 0.0
    parcalar = {
        "taban": taban,
        "insan": insan,
        "alarm": alarm,
        "karmasiklik": karmasiklik,
        "rapor": rapor,
    }
    return {
        "kademe": k,
        "saat": round(sum(parcalar.values()), 2),
        **{a: round(v, 2) for a, v in parcalar.items()},
    }


def istatistik(degerler: list[float], bant: float) -> dict[str, Any]:
    """Dagilimin dengesi: ortalama, degisim katsayisi, en cok/en az orani, Gini, ortalamanin +-bant'inda kalan adet."""
    if not degerler:
        return {
            "adet": 0,
            "ort": 0.0,
            "cv": 0.0,
            "en_az": 0.0,
            "en_cok": 0.0,
            "oran": 0.0,
            "gini": 0.0,
            "bant_ici": 0,
        }
    ort = statistics.fmean(degerler)
    sirali = sorted(degerler)
    n = len(sirali)
    toplam = sum(sirali)
    gini = (
        sum((2 * i - n + 1) * v for i, v in enumerate(sirali)) / (n * toplam)
        if toplam > 0
        else 0.0
    )
    return {
        "adet": n, "ort": round(ort, 3), "cv": round(statistics.pstdev(degerler) / ort, 4) if ort else 0.0,
        "en_az": round(sirali[0], 3), "en_cok": round(sirali[-1], 3), "oran": round(sirali[-1] / sirali[0], 2) if sirali[0] > 0 else 0.0,
        "gini": round(gini, 4), "bant_ici": sum(1 for d in degerler if ort and abs(d / ort - 1) <= bant + 1e-9),
    }  # fmt: skip


def _sapma(yuk: dict[int, float], kap: dict[int, float], hedef: float) -> float:
    """Adil paydan sapmalarin kareleri toplami (saat): adil pay = ekip doluluk orani x kapasite."""
    return sum((yuk[t] - hedef * kap[t]) ** 2 for t in kap)


def dengele(
    tamlar: dict[int, float],
    musteriler: dict[int, tuple[int | None, float]],
    bant: float,
    en_cok: int,
) -> tuple[list[dict[str, Any]], dict[int, float]]:
    """En az tasimayla dengeleme. tamlar: {tam: kapasite saat}; musteriler: {musteri: (sahip tam, saat)}.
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
        return (
            all(abs(yuk[t] / kap[t] / hedef - 1) <= bant for t in kap)
            if hedef
            else True
        )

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
                    yeni = _sapma(
                        {
                            **yuk,
                            kaynak: yuk[kaynak] - saat[m],
                            hedef_tam: yuk[hedef_tam] + saat[m],
                        },
                        kap,
                        hedef,
                    )
                    if en_iyi is None or yeni < en_iyi[0]:
                        en_iyi = (yeni, ("tasi", m, kaynak, hedef_tam, None))
                for m in liste:  # takas
                    for n in bagli.get(hedef_tam, []):
                        fark = saat[m] - saat[n]
                        yeni = _sapma(
                            {
                                **yuk,
                                kaynak: yuk[kaynak] - fark,
                                hedef_tam: yuk[hedef_tam] + fark,
                            },
                            kap,
                            hedef,
                        )
                        if en_iyi is None or yeni < en_iyi[0]:
                            en_iyi = (yeni, ("takas", m, kaynak, hedef_tam, n))
        if en_iyi is None or en_iyi[0] >= simdiki - 1e-6:
            break
        _, (tur, m, kaynak, hedef_tam, n) = en_iyi
        once = {
            kaynak: yuk[kaynak] / kap[kaynak],
            hedef_tam: yuk[hedef_tam] / kap[hedef_tam],
        }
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


# --- canli veri ------------------------------------------------------------------------------------------------------------------
def _musteri_girdileri(db: Session) -> list[dict[str, Any]]:
    """Cati musteriler: skor, sahip ve (cati + istirakler) toplam sayaclari. Sayaclar gunluk isci ozetinden (util_source_summary)."""
    ozet = gunluk.ozetler(db)
    istirakler: dict[int, list[Customer]] = defaultdict(list)
    for c in db.scalars(select(Customer).where(Customer.parent_id.is_not(None))):
        istirakler[c.parent_id].append(c)  # type: ignore[index]
    satirlar = []
    for c in servis.cati_musteriler(db):
        iler = istirakler.get(c.id, [])
        servisler = gunluk.grup_birlesimi(ozet, c, iler, "servisler") or []
        satirlar.append({
            "id": c.id, "ad": c.name, "segment": c.segment or "", "sahip": c.owner_id, "skor": c.score or None,
            "alarm": gunluk.grup_toplami(ozet, c, iler, "alarm") or 0, "sikayet": gunluk.grup_toplami(ozet, c, iler, "sikayet") or 0,
            "talep": gunluk.grup_toplami(ozet, c, iler, "talep") or 0, "lokasyon": gunluk.grup_toplami(ozet, c, iler, "lokasyon") or 0,
            "servis": len(servisler), "rapor": rapor_bekleniyor_mu(c), "istirak": len(iler),
        })  # fmt: skip
    return satirlar


def _gecen_ay(bugun: date) -> float:
    return max(1.0, (bugun - date(bugun.year, 1, 1)).days / 30.4)


def tam_personeli(db: Session) -> list[AppUser]:
    """Puanlamaya giren TAM personeli (skor agaciyla ayni kume)."""
    disi = set(db.scalars(select(ScoringExclusion.user_id)))
    return [u for u in servis._tam_personel(db) if u.id not in disi]


def efor_listesi(db: Session, p: dict[str, float], bugun: date) -> list[dict[str, Any]]:
    """Cati musteriler + aylik efor saati (m["efor"]). Sayaclar yil basindan beri; gecen ay sayisiyla aylik ortalamaya cevrilir."""
    gecen_ay = _gecen_ay(bugun)
    musteriler = _musteri_girdileri(db)
    for m in musteriler:
        m["efor"] = musteri_saati(m, p, gecen_ay)
    return musteriler


def bugun_tr() -> date:
    return datetime.now(TR).date()


def hesapla(
    db: Session,
    ham_parametreler: dict[str, Any] | None = None,
    bugun: date | None = None,
) -> dict[str, Any]:
    """Kapasite modelinin tum sonucu (hicbir sey yazilmaz). bugun: testler icin."""
    p = parametreleri_coz(ham_parametreler)
    bugun = bugun or bugun_tr()
    ay_bas, ay_son = (
        bugun.replace(day=1),
        bugun.replace(day=monthrange(bugun.year, bugun.month)[1]),
    )
    gecen_ay = _gecen_ay(bugun)

    tamlar = tam_personeli(db)
    musteriler = efor_listesi(db, p, bugun)
    tam_idler = {u.id for u in tamlar}

    kapasite: dict[int, float] = {}
    gun_bilgisi: dict[int, dict[str, float]] = {}
    for u in tamlar:
        g = calisilabilir_gun(u.username, ay_bas, ay_son)
        gun_bilgisi[u.id] = g
        kapasite[u.id] = round(
            g["calisilabilir"] * p["gunluk_saat"] * (1 - p["idari_pay"]), 2
        )

    yuk: dict[int, float] = dict.fromkeys(tam_idler, 0.0)
    atanan: dict[int, list[dict[str, Any]]] = defaultdict(list)
    atanmamis = []
    for m in musteriler:
        if m["sahip"] in tam_idler:
            yuk[m["sahip"]] += m["efor"]["saat"]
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
            "id": u.id, "ad": u.display_name or u.username, "musteri": len(ms), "saat": round(yuk[u.id], 1),
            "is_gunu": gun_bilgisi[u.id]["is_gunu"], "calisilabilir_gun": gun_bilgisi[u.id]["calisilabilir"],
            "kapasite": kapasite[u.id], "doluluk": round(doluluk, 3), "ekibe_gore": round(doluluk / ekip_doluluk - 1, 3) if ekip_doluluk else 0.0,
            "durum": durum(doluluk, p),
            "bant_ici": bool(ekip_doluluk and abs(doluluk / ekip_doluluk - 1) <= p["denge_bandi"] + 1e-9),
            "kademeler": {k: sum(1 for m in ms if m["efor"]["kademe"] == k) for k in ("yuksek", "orta", "standart")},
            "mevcut_toplam_puan": round(sum(skorlar), 1), "mevcut_agirlik": round(sum(skorlar) / len(ms), 1) if ms else None,
        })  # fmt: skip
    satirlar.sort(key=lambda s: -s["doluluk"])

    # dengeleme onerisi (en az tasima) + referans (sifirdan)
    girdi = {
        m["id"]: (m["sahip"], m["efor"]["saat"])
        for m in musteriler
        if m["sahip"] in tam_idler
    }
    oneriler_ham, son_yuk = dengele(
        kapasite, girdi, p["denge_bandi"], int(p["en_cok_tasima"])
    )
    sifir_yuk, sifir_atama = sifirdan_dagit(kapasite, girdi)
    ad = {m["id"]: m for m in musteriler}
    tam_ad = {u.id: u.display_name or u.username for u in tamlar}
    oneriler = []
    for o in oneriler_ham:
        m = ad[o["musteri_id"]]
        n = ad.get(o["karsi_musteri_id"]) if o["karsi_musteri_id"] else None
        oneriler.append({
            "tur": o["tur"], "musteri": m["ad"], "musteri_id": m["id"], "segment": m["segment"], "saat": m["efor"]["saat"],
            "kimden": tam_ad[o["kimden"]], "kime": tam_ad[o["kime"]],
            "karsi_musteri": n["ad"] if n else None, "karsi_saat": n["efor"]["saat"] if n else None,
            "once": {tam_ad[t]: v for t, v in o["once"].items()}, "sonra": {tam_ad[t]: v for t, v in o["sonra"].items()},
        })  # fmt: skip
    sonra_satir = {
        t: son_yuk.get(t, 0.0) / kapasite[t] for t in kapasite if kapasite[t] > 0
    }
    tasinan_sifir = sum(1 for mid, t in sifir_atama.items() if girdi[mid][0] != t)
    en_yuksek = sorted(musteriler, key=lambda m: -m["efor"]["saat"])[:10]
    return {
        "donem": {
            "yil": bugun.year,
            "ay": bugun.month,
            "gecen_ay": round(gecen_ay, 1),
            "tarih": bugun.isoformat(),
        },
        "parametreler": p,
        "ozet": {
            "tam": len(tamlar),
            "musteri": len(musteriler),
            "atanmamis": len(atanmamis),
            "skorsuz": sum(1 for m in musteriler if not m["skor"]),
            "toplam_saat": round(ekip_yuk, 1),
            "toplam_kapasite": round(ekip_kap, 1),
            "ekip_doluluk": round(ekip_doluluk, 3),
            "durumlar": {
                d: sum(1 for s in satirlar if s["durum"] == d)
                for d in ("asiri", "yuksek", "dengeli", "dusuk")
            },
        },
        "tamlar": satirlar,
        "denge": {
            "once": istatistik(_dolulukler(yuk, kapasite), p["denge_bandi"]),
            "sonra": istatistik(list(sonra_satir.values()), p["denge_bandi"]),
            "sifirdan": {
                **istatistik(_dolulukler(sifir_yuk, kapasite), p["denge_bandi"]),
                "tasinan": tasinan_sifir,
            },
            "tasinan": len(
                {o["musteri_id"] for o in oneriler}
                | {o["karsi_musteri_id"] for o in oneriler_ham if o["karsi_musteri_id"]}
            ),
        },
        "oneriler": oneriler,
        "sonra": [
            {"ad": tam_ad[t], "doluluk": round(v, 3)}
            for t, v in sorted(sonra_satir.items(), key=lambda kv: -kv[1])
        ],
        "en_yuksek_efor": [
            {
                "ad": m["ad"],
                "segment": m["segment"],
                "tam": tam_ad.get(m["sahip"]),
                "skor": m["skor"],
                **m["efor"],
            }
            for m in en_yuksek
        ],
        "kademe_ozeti": {
            k: sum(1 for m in musteriler if m["efor"]["kademe"] == k)
            for k in ("yuksek", "orta", "standart")
        },
    }

# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""Excel atama modeli - DEMO (2026-11-28 kullanici: "yukledigim excel icin buton; modeli panelde denesin").

Dosya: "Guncel_TAM_Musteri_Atama.xlsx" bicimi - bir sayfada Musteri Adi / Atanan TAM / uc puan sutunu (3-5-10; basliktaki "(%30)" agirlik)
ve Segment. Agirlikli puan = sum(puan x agirlik); TAM yuku = TAM'in musterilerinin puan toplami (Excel'deki "Portfoy Yuku").
Dosya yalniz bu istekte bellekte okunur: HICBIR SEY KAYDEDILMEZ (ne dosya ne atama); panelin skoru ve atamalari degismez.
Sonuc, panelin kapasite modeliyle (kapasite.py) ayni dengeyi olcuyle karsilastirilir: ad eslesmesi (Excel'de Musteri No yok) -> eslesen
musterilerde ayni TAM orani, puan ve efor korelasyonu, TAM yuklerinin sirasi.
"""

from __future__ import annotations

import io
import re
import statistics
from collections import Counter, defaultdict
from typing import Any

from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.dil import m
from app.ortak import UygulamaHatasi, normal
from app.skor import kapasite

EN_COK_SATIR = 5000
_SIRKET_EKLERI = {
    "as",
    "a",
    "s",
    "anonim",
    "sirketi",
    "sirket",
    "ticaret",
    "ve",
    "san",
    "tic",
    "ltd",
    "sti",
    "limited",
    "inc",
}


def ad_anahtari(ad: object) -> str:
    """Musteri adi eslestirme anahtari: Turkce harf / buyuk-kucuk / noktalama ve sirket eki farksiz."""
    parcalar = re.sub(r"[^a-z0-9]+", " ", normal(ad)).split()
    return " ".join(p for p in parcalar if p not in _SIRKET_EKLERI)


def spearman(a: list[float], b: list[float]) -> float | None:
    """Sira korelasyonu (esit degerlerde ortalama sira). 3'ten az ya da sabit dizide None."""
    if len(a) != len(b) or len(a) < 3:
        return None

    def sira(x: list[float]) -> list[float]:
        sirali = sorted(range(len(x)), key=lambda i: x[i])
        sonuc = [0.0] * len(x)
        i = 0
        while i < len(sirali):
            j = i
            while j + 1 < len(sirali) and x[sirali[j + 1]] == x[sirali[i]]:
                j += 1
            for k in range(i, j + 1):
                sonuc[sirali[k]] = (i + j) / 2 + 1
            i = j + 1
        return sonuc

    ra, rb = sira(a), sira(b)
    sa, sb = statistics.pstdev(ra), statistics.pstdev(rb)
    if not sa or not sb:
        return None
    ma, mb = statistics.fmean(ra), statistics.fmean(rb)
    return round(
        sum((x - ma) * (y - mb) for x, y in zip(ra, rb, strict=True))
        / (len(ra) * sa * sb),
        3,
    )


def _sayi(deger: object) -> float | None:
    try:
        return (
            float(str(deger).replace(",", "."))
            if deger is not None and str(deger).strip() != ""
            else None
        )
    except ValueError:
        return None


def oku(veri: bytes) -> dict[str, Any]:
    """Dosyadaki musteri satirlari + agirliklar. Bicim tanınmazsa 400."""
    try:
        kitap = load_workbook(io.BytesIO(veri), read_only=True, data_only=False)
    except Exception as e:  # bozuk / xlsx olmayan dosya
        raise UygulamaHatasi(
            400,
            m(
                "Dosya Excel (.xlsx) olarak okunamadı.",
                "The file could not be read as Excel (.xlsx).",
            ),
        ) from e
    for sayfa in kitap.worksheets:
        satirlar = sayfa.iter_rows(values_only=True)
        baslik = next(satirlar, None)
        if not baslik:
            continue
        ham = [str(h or "") for h in baslik]
        norm = [normal(h) for h in ham]
        sutun = {
            "ad": next((i for i, h in enumerate(norm) if "musteri adi" in h), None),
            "tam": next(
                (i for i, h in enumerate(norm) if "atanan" in h and "tam" in h), None
            ),
            "segment": next((i for i, h in enumerate(norm) if "segment" in h), None),
        }
        boyutlar = [
            (i, ad)
            for ad in ("altyapi", "operasyonel", "stratejik")
            for i, h in enumerate(norm)
            if ad in h and "skor" in h
        ]
        if sutun["ad"] is None or sutun["tam"] is None or not boyutlar:
            continue
        agirlik = {}
        for i, ad in boyutlar:
            yuzde = re.search(r"%\s*(\d+(?:[.,]\d+)?)", ham[i])
            agirlik[ad] = (
                float(yuzde.group(1).replace(",", ".")) / 100 if yuzde else 0.0
            )
        if not any(agirlik.values()):
            agirlik = dict.fromkeys((a for _, a in boyutlar), 1 / len(boyutlar))
        toplam = sum(agirlik.values())
        agirlik = {a: v / toplam for a, v in agirlik.items()}
        musteriler, atlanan = [], 0
        for satir in satirlar:
            if len(musteriler) + atlanan >= EN_COK_SATIR:
                break
            ad = (
                str(satir[sutun["ad"]] or "").strip()
                if sutun["ad"] < len(satir)
                else ""
            )
            tam = (
                str(satir[sutun["tam"]] or "").strip()
                if sutun["tam"] < len(satir)
                else ""
            )
            puanlar = {
                a: _sayi(satir[i]) if i < len(satir) else None for i, a in boyutlar
            }
            if not ad and not tam and all(v is None for v in puanlar.values()):
                continue  # bos satir
            if not ad or not tam or any(v is None for v in puanlar.values()):
                atlanan += 1
                continue
            seg = (
                str(satir[sutun["segment"]] or "").strip()
                if sutun["segment"] is not None and sutun["segment"] < len(satir)
                else ""
            )
            musteriler.append(
                {
                    "ad": ad,
                    "tam": tam,
                    "segment": seg,
                    "boyut": puanlar,
                    "puan": round(sum(puanlar[a] * agirlik[a] for a in puanlar), 4),
                }
            )
        return {
            "sayfa": sayfa.title,
            "agirlik": agirlik,
            "musteriler": musteriler,
            "atlanan": atlanan,
        }
    raise UygulamaHatasi(
        400,
        m(
            "Beklenen sütunlar bulunamadı: Müşteri Adı, Atanan TAM ve Altyapı / Operasyonel / Stratejik skor sütunları.",
            "Expected columns not found: customer name, assigned TAM and the infrastructure / operational / strategic score columns.",
        ),
    )


def analiz(db: Session, veri: bytes, dosya: str, bugun=None) -> dict[str, Any]:
    """Excel atamasinin denge analizi + panelle karsilastirma. Hicbir sey yazilmaz."""
    okunan = oku(veri)
    musteriler = okunan["musteriler"]
    if not musteriler:
        raise UygulamaHatasi(
            400,
            m(
                "Dosyada geçerli müşteri satırı yok.",
                "The file has no valid customer rows.",
            ),
        )
    p = kapasite.parametreleri_coz(None)
    bant = p["denge_bandi"]

    yuk: dict[str, float] = defaultdict(float)
    sayi: Counter[str] = Counter()
    seg: dict[str, Counter[str]] = defaultdict(Counter)
    yuksek: Counter[str] = Counter()
    for c in musteriler:
        yuk[c["tam"]] += c["puan"]
        sayi[c["tam"]] += 1
        seg[c["tam"]][c["segment"] or "—"] += 1
        yuksek[c["tam"]] += 1 if c["puan"] >= 8 else 0
    ort = statistics.fmean(yuk.values())

    # panel karsiligi (ad eslesmesi)
    bugun = bugun or kapasite.bugun_tr()
    panel = kapasite.efor_listesi(db, p, bugun)
    tamlar = kapasite.tam_personeli(db)
    tam_ad = {u.id: u.display_name or u.username for u in tamlar}
    panel_anahtar = {ad_anahtari(c["ad"]): c for c in panel}
    eslesme: list[tuple[dict, dict]] = []
    for c in musteriler:
        a = ad_anahtari(c["ad"])
        hedef = panel_anahtar.get(a)
        if hedef is None and len(a) >= 5:
            adaylar = [
                pc
                for k, pc in panel_anahtar.items()
                if len(k) >= 5 and (a in k or k in a)
            ]
            hedef = adaylar[0] if len(adaylar) == 1 else None
        if hedef is not None:
            eslesme.append((c, hedef))
    ayni = sum(
        1
        for c, pc in eslesme
        if normal(tam_ad.get(pc["sahip"], "")) == normal(c["tam"])
    )
    skorlu = [(c, pc) for c, pc in eslesme if pc["skor"]]
    model = kapasite.hesapla(db, None, bugun)
    model_doluluk = {normal(t["ad"]): t for t in model["tamlar"]}
    ortak_tam = [t for t in yuk if normal(t) in model_doluluk]

    tamlar_cikti = []
    for t, y in sorted(yuk.items(), key=lambda kv: -kv[1]):
        pt = model_doluluk.get(normal(t))
        tamlar_cikti.append({
            "ad": t, "musteri": sayi[t], "yuk": round(y, 2), "ort_puan": round(y / sayi[t], 2), "ekibe_gore": round(y / ort - 1, 3),
            "bant_ici": abs(y / ort - 1) <= bant + 1e-9, "yuksek_musteri": yuksek[t], "segmentler": dict(seg[t].most_common()),
            "panel_doluluk": pt["doluluk"] if pt else None, "panel_musteri": pt["musteri"] if pt else None,
        })  # fmt: skip
    boyut_dagilim = {
        a: dict(sorted(Counter(c["boyut"][a] for c in musteriler).items()))
        for a in okunan["agirlik"]
    }
    return {
        "dosya": dosya,
        "sayfa": okunan["sayfa"],
        "agirlik": {a: round(v, 3) for a, v in okunan["agirlik"].items()},
        "musteri": len(musteriler),
        "tam": len(yuk),
        "atlanan": okunan["atlanan"],
        "bant": bant,
        "denge": kapasite.istatistik(list(yuk.values()), bant),
        "adet_dengesi": kapasite.istatistik([float(v) for v in sayi.values()], bant),
        "puan": {
            "ort": round(statistics.fmean(c["puan"] for c in musteriler), 2),
            "benzersiz": len({round(c["puan"], 2) for c in musteriler}),
            "boyut_dagilimi": boyut_dagilim,
        },
        "tamlar": tamlar_cikti,
        "karsilastirma": {
            "panel_musteri": len(panel),
            "eslesen": len(eslesme),
            "eslesme_orani": round(len(eslesme) / len(musteriler), 3),
            "ayni_tam": ayni,
            "ayni_tam_orani": round(ayni / len(eslesme), 3) if eslesme else None,
            "puan_skor_spearman": spearman(
                [c["puan"] for c, pc in skorlu], [pc["skor"] for c, pc in skorlu]
            ),
            "puan_efor_spearman": spearman(
                [c["puan"] for c, pc in eslesme],
                [pc["efor"]["saat"] for c, pc in eslesme],
            ),
            "tam_yuk_spearman": spearman(
                [yuk[t] for t in ortak_tam],
                [model_doluluk[normal(t)]["doluluk"] for t in ortak_tam],
            ),
            "ortak_tam": len(ortak_tam),
            "model": {
                "denge": model["denge"]["once"],
                "ekip_doluluk": model["ozet"]["ekip_doluluk"],
            },
        },
    }

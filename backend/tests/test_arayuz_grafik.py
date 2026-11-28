# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAMLIFE paneli - izinsiz kopyalanamaz, dagitilamaz.
"""Aylik rapor devre grafigi (derlenmis ekran-react/dist/rapor-trafik.js) Node'da gercek bicimli veriyle uretilir.
2026-11-27: renk satirina yorum eklenince gecikme/jitter/kayip/erisim renkleri tanimsiz kaldi, grafik coktu ve rapora hic gorsel
eklenmedi; bu test o sinifi yakalar. 2026-11-28: ozet kutucuklarinda ortalamanin altindaki maks / en yuksek satiri silikti (11 px,
birimsiz); simdi kalin 14 px ve birimli, sigmayan deger kirpilmaz kuculur. Node yoksa atlanir."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[2]
BETIK = KOK / "ekran-react" / "dist" / "rapor-trafik.js"
DENEME = Path(__file__).parent / "arayuz" / "grafik_dene.js"


def _veri() -> dict:
    t0 = 1_793_000_000_000
    kalite = [[t0 + i * 3_600_000, 1.0 if i != 5 else 0.0, 0.005, 0.0004, 0.0, 1] for i in range(48)]
    trafik = [[t0 + i * 7_200_000, 120e6 + i * 1e6, 40e6] for i in range(24)]
    return {
        "yil": 2026, "ay": 11, "aralik": {"bas_ms": t0, "bit_ms": t0 + 48 * 3_600_000},
        "ayar": {"metrikler": ["erisim", "trafik", "kayip", "jitter", "gecikme"], "aralik": None},
        "devreler": [{
            "id": 1, "ci": "ci-ornek", "baslik": "Merkez hat", "durum": "hazir", "cekildi": "2026-11-27T10:00:00", "exchours": "",
            "ozet": {"erisilebilirlik": 0.98, "gecikme": 0.005, "jitter": 0.0004, "kayip": 0.0}, "noktalar": kalite,
            "trafik": {"adim": 7200, "noktalar": trafik, "giris": {"son": 143e6, "en_yuksek": 143e6, "ort": 131.5e6},
                       "cikis": {"son": 40e6, "en_yuksek": 40e6, "ort": 40e6}},
        }],
    }  # fmt: skip


def _calistir(tmp_path: Path, veri: dict, ad: str, tuval: str = "") -> dict:
    """tuval: '' = tuval yok (karakter sayisiyla tahmin), 'genis' / 'dar' = sahte tuval (tarayicidaki olcum yolu), bkz grafik_dene.js"""
    dosya = tmp_path / f"{ad}.json"
    dosya.write_text(json.dumps(veri), encoding="utf-8")
    komut = ["node", str(DENEME), str(BETIK), str(dosya), *([tuval] if tuval else [])]
    r = subprocess.run(komut, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]
    return json.loads(r.stdout)


def _punto(font: str) -> tuple[int, float]:
    """'800 14px Segoe UI...' -> (800, 14.0)"""
    agirlik, boyut = re.match(r"(\d+) ([\d.]+)px", font).groups()
    return int(agirlik), float(boyut)


def _kontrast(a: str, b: str) -> float:
    """WCAG kontrast orani; renkler '#rrggbb'."""

    def parlaklik(renk: str) -> float:
        r, g, mavi = ((c / 255) for c in (int(renk[i : i + 2], 16) for i in (1, 3, 5)))
        r, g, mavi = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, mavi))
        return 0.2126 * r + 0.7152 * g + 0.0722 * mavi

    acik, koyu = sorted((parlaklik(a), parlaklik(b)), reverse=True)
    return (acik + 0.05) / (koyu + 0.05)


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_rapor_grafigi_tum_paneller_ve_gorsel_uretilir(tmp_path):
    sonuc = _calistir(tmp_path, _veri(), "veri")
    assert sonuc["hata"] == ""
    assert sonuc["paneller"] == ["Availability", "Trafik", "Delay & Jitter", "Packet Loss"]
    assert sonuc["seri"] == 6 and sonuc["gorsel"] == 1  # rapora bir gorsel eklenir

    # 2026-11-28 kullanici: "aylik ortalamanin altindaki max (peak) silik gozukuyor": her kutuda tepe satiri BIRIMLI, sayi 800 / 14 px
    # (gecikme / jitter / kayipta "En yuksek", trafikte "Maks")
    tepe = {t["metin"]: t for t in sonuc["tepe"]}
    assert set(tepe) == {"Maks 143 Mbps", "Maks 40,0 Mbps", "En yüksek 5,00 ms", "En yüksek 0,40 ms", "En yüksek %0,00"}
    assert all(_punto(t["deger_font"]) == (800, 14.0) and _punto(t["etiket_font"]) == (700, 12.0) for t in tepe.values())

    # ... koyu renkli (kutu dolgusuna karsi WCAG >= 7:1): soluk renk "silik" sikayetini geri getirir
    dolgu = sonuc["kutular"][0]["fill"]
    assert all(_kontrast(t[alan], dolgu) >= 7 for t in tepe.values() for alan in ("deger_fill", "etiket_fill"))

    # ... ve kutunun icinde: satirlar ust uste binmez, son satir kutudan tasmaz (trafik kutusu 4 satir: baslik, ortalama, maks, son)
    for kutu in sonuc["kutular"]:
        satirlar = sorted(kutu["satirlar"], key=lambda s: s["top"])
        assert all(sonraki["top"] - once["top"] >= once["punto"] for once, sonraki in zip(satirlar, satirlar[1:]))
        assert satirlar[-1]["top"] + satirlar[-1]["punto"] * 1.2 <= kutu["top"] + kutu["yukseklik"]
    assert sorted(len(k["satirlar"]) for k in sonuc["kutular"]) == [3, 3, 3, 3, 4, 4]
    assert len(sonuc["idler"]) == len(set(sonuc["idler"]))  # ayni id'li iki oge gercek ECharts'ta tum grafigi dusurur

    # sigmayan deger "..." ile kirpilip birimi yutmaz (6 kutuda 5 haneli ms): puntosu kuculur
    uc = _veri()
    uc["devreler"][0]["noktalar"][3][2] = 12.345  # saniye: 12.345 ms
    kucuk = {t["metin"]: t for t in _calistir(tmp_path, uc, "uc")["tepe"]}["En yüksek 12.345 ms"]
    assert (_punto(kucuk["deger_font"])[1], _punto(kucuk["etiket_font"])[1]) != (14.0, 12.0)

    # tarayicidaki olcum yolu (tuvalde measureText): cok genis olcum en kucuk puntoya indirir, dar olcum varsayilani korur
    genis = _calistir(tmp_path, _veri(), "genis", tuval="genis")["tepe"]
    assert {_punto(t["deger_font"])[1] for t in genis} == {11.0} and {_punto(t["etiket_font"])[1] for t in genis} == {10.0}
    dar = _calistir(tmp_path, _veri(), "dar", tuval="dar")["tepe"]
    assert {_punto(t["deger_font"])[1] for t in dar} == {14.0} and {_punto(t["etiket_font"])[1] for t in dar} == {12.0}

    # dist, public ve dist-demo kopyalari ayni kalir (README 9): vite derlemesi public'i dist'e kopyalar, unutulan kopya eski gorunumu geri getirir
    for kopya in ("public", "dist-demo"):
        assert (KOK / "ekran-react" / kopya / "rapor-trafik.js").read_bytes() == BETIK.read_bytes(), kopya

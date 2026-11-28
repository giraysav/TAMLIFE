# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAMLIFE paneli - izinsiz kopyalanamaz, dagitilamaz.
"""Aylik rapor devre grafigi (derlenmis ekran-react/dist/rapor-trafik.js) Node'da gercek bicimli veriyle uretilir.
2026-11-27: renk satirina yorum eklenince gecikme/jitter/kayip/erisim renkleri tanimsiz kaldi, grafik coktu ve rapora hic gorsel
eklenmedi; bu test o sinifi yakalar. 2026-11-28: ozet kutucuklarinda yalniz aylik ortalama ve peak ("<deger> / Maks") yazilir, ikisi ayni
punto (20 px, sigmazsa tum kutularda birlikte kuculur), "Son" degeri yok. Node yoksa atlanir."""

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

    # 2026-11-28 kullanici: "rapora eklenen grafige nw_li (CI adi) bilgisi ekleme, sadece grafige verilen isim": ad verilmisse gorselde ve
    # rapordaki baslikta CI adi gecmez; ad bos ise (baska ad yok) CI adi yazilir
    assert "Merkez hat" in sonuc["metinler"] and not any("ci-ornek" in m for m in sonuc["metinler"])
    assert sonuc["basliklar"][0].startswith("Merkez hat — ") and "ci-ornek" not in sonuc["basliklar"][0]
    adsiz = _veri()
    adsiz["devreler"][0]["baslik"] = ""
    adsiz = _calistir(tmp_path, adsiz, "adsiz")
    assert "ci-ornek" in adsiz["metinler"] and adsiz["basliklar"][0].startswith("ci-ornek — ")

    # 2026-11-28 kullanici: kutuda yalniz aylik ortalama ve peak; peak "<deger> / Maks" yazilir ("Maks <deger>" degil), "Son" degeri
    # yok, ortalama ile peak AYNI punto ve agirlikta (tum kutularda ortak punto)
    tepe = {t["metin"]: t for t in sonuc["tepe"]}
    assert set(tepe) == {"143 Mbps / Maks", "40,0 Mbps / Maks", "5,00 ms / Maks", "0,40 ms / Maks", "%0,00 / Maks"}
    assert not any("Son" in k["metin"] or "Last" in k["metin"] for k in sonuc["ort"] + sonuc["tepe"])
    boyutlar = {_punto(t["deger_font"]) for t in tepe.values()} | {_punto(t["etiket_font"]) for t in tepe.values()}
    assert len(boyutlar) == 2 and len({b for _, b in boyutlar}) == 1  # deger 800 / "/ Maks" 700, ayni boyut
    ort_boyut = {_punto(o["font"]) for o in sonuc["ort"] if o["metin"] in {"131,5 Mbps", "40,0 Mbps", "0,50 ms", "0,04 ms", "%0,000"}}
    assert {b for _, b in ort_boyut} == {b for _, b in boyutlar}, "ortalama ve peak ayni boyutta olmali"
    assert {a for a, _ in ort_boyut} == {800}

    # ... koyu renkli (kutu dolgusuna karsi WCAG >= 7:1): soluk renk "silik" sikayetini geri getirir
    dolgu = sonuc["kutular"][0]["fill"]
    assert all(_kontrast(t[alan], dolgu) >= 7 for t in tepe.values() for alan in ("deger_fill", "etiket_fill"))

    # ... ve kutunun icinde: satirlar ust uste binmez, son satir kutudan tasmaz (her kutu 3 satir: baslik, ortalama, peak / olcum notu)
    for kutu in sonuc["kutular"]:
        satirlar = sorted(kutu["satirlar"], key=lambda s: s["top"])
        assert all(sonraki["top"] - once["top"] >= once["punto"] for once, sonraki in zip(satirlar, satirlar[1:]))
        assert satirlar[-1]["top"] + satirlar[-1]["punto"] * 1.2 <= kutu["top"] + kutu["yukseklik"]
    assert [len(k["satirlar"]) for k in sonuc["kutular"]] == [3] * 6
    assert len(sonuc["idler"]) == len(set(sonuc["idler"]))  # ayni id'li iki oge gercek ECharts'ta tum grafigi dusurur

    # sigmayan deger "..." ile kirpilip birimi yutmaz (6 kutuda 6 haneli ms): ortak punto kuculur
    uc = _veri()
    uc["devreler"][0]["noktalar"][3][2] = 123.456  # saniye: 123.456 ms
    kucuk = _calistir(tmp_path, uc, "uc")
    assert "123.456 ms / Maks" in {t["metin"] for t in kucuk["tepe"]}
    assert max(b for _, b in {_punto(t["deger_font"]) for t in kucuk["tepe"]}) < max(b for _, b in boyutlar)

    # tarayicidaki olcum yolu (tuvalde measureText): cok genis olcum en kucuk puntoya indirir, dar olcum 20 px'te birakir
    genis = _calistir(tmp_path, _veri(), "genis", tuval="genis")
    assert {_punto(t["deger_font"])[1] for t in genis["tepe"]} == {12.0} and {_punto(o["font"])[1] for o in genis["ort"]} == {12.0}
    dar = _calistir(tmp_path, _veri(), "dar", tuval="dar")
    assert {_punto(t["deger_font"])[1] for t in dar["tepe"]} == {20.0} and {_punto(o["font"])[1] for o in dar["ort"]} == {20.0}

    # dist, public ve dist-demo kopyalari ayni kalir (README 9): vite derlemesi public'i dist'e kopyalar, unutulan kopya eski gorunumu geri getirir
    for kopya in ("public", "dist-demo"):
        assert (KOK / "ekran-react" / kopya / "rapor-trafik.js").read_bytes() == BETIK.read_bytes(), kopya

# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAMLIFE paneli - izinsiz kopyalanamaz, dagitilamaz.
"""El yazisi arayuz betikleri ve proje ekibi bilgisi tutarliligi (2026-12-01 inceleme bulgusu).

* telif.js, yz-analiz.js ve rapor-trafik.js uc yerde durur: public/ (kaynak), dist/ (canli), dist-demo/. Vite derlemesi public'i dist'e AYNEN kopyalar; unutulan
  bir kopya sonraki derlemede yeni gorunumu eskisiyle ezer ve hicbir sey dusmezdi (README 9).
* Proje ekibi arayuzde yalniz telif.js'tedir; NOTICE ve README'deki liste belge kopyasidir: ekip degisince ucu birlikte guncellenmeli.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[2]
ARAYUZ = KOK / "ekran-react"
BETIKLER = ("telif.js", "yz-analiz.js", "rapor-trafik.js", "duzen.css")


@pytest.mark.parametrize("ad", BETIKLER)
def test_el_yazisi_betigin_public_ve_dist_demo_kopyalari_dist_ile_ayni(ad):
    dist = ARAYUZ / "dist" / ad
    assert dist.is_file(), f"dist/{ad} yok"
    for kopya in ("public", "dist-demo"):
        assert (ARAYUZ / kopya / ad).read_bytes() == dist.read_bytes(), f"{kopya}/{ad} dist/{ad} ile ayni degil (uc kopya birlikte guncellenir)"


def test_proje_ekibi_telif_js_ile_notice_ve_readme_de_ayni():
    kaynak = (ARAYUZ / "public" / "telif.js").read_text(encoding="utf-8")
    adlar = [ad for blok in re.findall(r"ad:\s*\[([^\]]*)\]", kaynak) for ad in re.findall(r'"([^"]+)"', blok)]
    assert len(adlar) == 6, adlar  # ekip degisirse bu sayi ve belgeler birlikte guncellenir
    for belge in ("NOTICE", "README.md"):
        metin = (KOK / belge).read_text(encoding="utf-8")
        eksik = [ad for ad in adlar if ad not in metin]
        assert not eksik, f"{belge} proje ekibi listesinde yok: {eksik} (telif.js ile belgeler birlikte guncellenir)"

# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""Modele giden verinin takma adlandirilmasi (2026-11-29 kullanici karari: "takma adli"). Projedeki "musteri / lokasyon adi gonderilmez"
kurali ajan icin de gecerlidir; ajan yine de musteriler arasinda karsilastirma yapabilsin diye her varlik KOD alir:
  Musteri-07, CI-12, TAM-03 ... Kodlar yalniz bu analizin icinde tutarlidir; yanittaki kodlar yerelde gercek adla degistirilir (coz).
Modlar (TAMLIFE_YZ_VERI_MODU):
  takma  (varsayilan) : adlar kodlanir; serbest metindeki bilinen adlar ve CI adlari da kodlanir
  gercek              : adlar oldugu gibi gider (veri politikasi onayi gerekir); kod yine arac tanimlayicisidir
  sayi                : adlar ve serbest metin gitmez; yalniz sayilar
Her modda IP adresi, e-posta ve telefon numarasi serbest metinden SILINIR (CLAUDE.md veri kurali: IP / e-posta alinmaz ve gosterilmez).
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable

IP = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
EPOSTA = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
TELEFON = re.compile(r"(?<!\w)(?:\+?90|0)?[\s-]?\(?5\d{2}\)?[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}(?!\d)")
CI_ADI = re.compile(r"\bnw_[a-z0-9_.\-]{6,}", re.IGNORECASE)
EN_KISA_AD = 4  # bundan kisa adlar serbest metinde aranmaz (yanlis eslesme: "FLO", "AFAD")
KOD_DESENI = re.compile(r"\b(Musteri|CI|TAM)-(\d{2,3})\b")
# Unvandaki sirket eki ("A.Ş.", "Anonim Şirketi", "Ltd. Şti.", "Tic. ..."): kullanici sorusunda "Alfa Holding" yazinca "Alfa Holding A.Ş." bulunsun
SIRKET_EKI = re.compile(r"\s+(?:a\.?\s?ş\.?|anonim\s+şirketi|anonim\s+sirketi|ltd\.?(?:\s+şti\.?)?|limited\s+şirketi|tic\..*|ticaret.*)$", re.IGNORECASE)


class Takma:
    """Bir analizin takma ad defteri. Ayni varlik hep ayni kodu alir; kodlar tahmin edilemez sirada degil, gorulme sirasindadir."""

    def __init__(self, mod: str = "takma") -> None:
        self.mod = mod
        self._ad: dict[str, str] = {}  # kod -> gercek ad
        self._kod: dict[tuple[str, int | str], str] = {}  # (tur, anahtar) -> kod
        self._kimlik: dict[str, int] = {}  # kod -> varlik kimligi (musteri / kisi)
        self._deseni: re.Pattern[str] | None = None
        self._bilinen: dict[str, tuple[str, int | str, str]] = {}  # kucuk harfli bilinen ad -> (tur, anahtar); kod ilk eslesmede verilir

    # --- kodlama ---------------------------------------------------------------------------------------------------------------
    def kod(self, tur: str, anahtar: int | str, ad: str = "") -> str:
        """Varligin kodu (tur: Musteri | CI | TAM). ad: geri koymak icin gercek ad."""
        k = self._kod.get((tur, anahtar))
        if k is None:
            k = f"{tur}-{sum(1 for t, _ in self._kod if t == tur) + 1:02d}"
            self._kod[(tur, anahtar)] = k
            if isinstance(anahtar, int):
                self._kimlik[k] = anahtar
        if ad and k not in self._ad:
            self._ad[k] = ad
        return k

    def kimlik(self, kod: str) -> int | None:
        """Arac girdisindeki kod -> varlik kimligi (bilinmeyen / uydurma kod: None)."""
        return self._kimlik.get(str(kod).strip())

    def adi(self, kod: str) -> str | None:
        return self._ad.get(kod)

    def goster(self, kod: str) -> dict[str, str]:
        """Arac ciktisina eklenecek ad alani: yalniz 'gercek' modda gercek ad (digerlerinde bos)."""
        return {"ad": self._ad[kod]} if self.mod == "gercek" and kod in self._ad else {}

    # --- serbest metin ---------------------------------------------------------------------------------------------------------
    def bilinenler(self, adlar: Iterable[tuple[str, str, int | str]]) -> None:
        """Serbest metinde aranacak bilinen adlar [(ad, tur, anahtar)]; eslesince kodlanir (kod o an verilir). Sirket eki atilmis kisa ad da
        (benzersizse) aranir; ayni ad birden cok varliga aitse (cati / istirak ayni unvan) ilk kayit kazanir."""
        kisa: dict[str, set[tuple[str, int | str]]] = defaultdict(set)
        for ad, tur, anahtar in adlar:
            if len(ad or "") < EN_KISA_AD:
                continue
            self._bilinen.setdefault(ad.lower(), (tur, anahtar, ad))
            alias = SIRKET_EKI.sub("", ad).strip()
            if alias != ad and len(alias) >= EN_KISA_AD:
                kisa[alias.lower()].add((tur, anahtar))
        for alias, varliklar in kisa.items():
            if len(varliklar) == 1 and alias not in self._bilinen:  # belirsiz kisa ad (iki farkli varlik) eklenmez
                tur, anahtar = next(iter(varliklar))
                self._bilinen[alias] = (tur, anahtar, alias)
        self._deseni = None

    def temizle(self, metin: object, azami: int = 400) -> str:
        """Veri (serbest metin): IP / e-posta / telefon silinir; takma modda bilinen adlar ve CI adlari kodlanir; sayi modunda metin gitmez."""
        return "" if self.mod == "sayi" else self._kodla(metin, azami, self.mod == "takma")

    def soru(self, metin: object, azami: int = 2000) -> str:
        """KULLANICI SORUSU: veri degil talimattir, sayi modunda da gider; ama adlar (gercek mod haric) ve IP / e-posta / telefon temizlenir."""
        return self._kodla(metin, azami, self.mod != "gercek")

    def _kodla(self, metin: object, azami: int, adlari_kodla: bool) -> str:
        s = str(metin or "")
        s = EPOSTA.sub("[e-posta]", s)
        s = IP.sub("[ip]", s)
        s = TELEFON.sub("[telefon]", s)
        if adlari_kodla:
            s = CI_ADI.sub(lambda g: self.kod("CI", g.group(0).lower()), s)
            if self._bilinen:
                if self._deseni is None:
                    ad_lari = sorted(self._bilinen, key=len, reverse=True)
                    self._deseni = re.compile(r"(?<!\w)(" + "|".join(re.escape(a) for a in ad_lari) + r")(?!\w)", re.IGNORECASE)
                s = self._deseni.sub(lambda g: self.kod(*self._bilinen[g.group(1).lower()]), s)
        return " ".join(s.split())[:azami]

    # --- yanit -----------------------------------------------------------------------------------------------------------------
    def coz(self, metin: str) -> str:
        """Modelin yanitindaki kodlari gercek adlarla degistirir (yalniz bu analizde gorulen kodlar). 'gercek' modda dokunmaz."""
        if self.mod != "takma":
            return metin
        return KOD_DESENI.sub(lambda g: self._ad.get(g.group(0), g.group(0)), metin)

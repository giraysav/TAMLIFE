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
import unicodedata
from collections import defaultdict
from collections.abc import Iterable

IP = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
EPOSTA = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
TELEFON = re.compile(r"(?<!\w)(?:\+?90|0)?[\s-]?\(?5\d{2}\)?[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}(?!\d)")
CI_ADI = re.compile(r"\bnw_[a-z0-9_.\-]{6,}", re.IGNORECASE)
EN_KISA_AD = 4  # bundan kisa adlar serbest metinde aranmaz (yanlis eslesme: "FLO", "AFAD")
# Yanitta geri koyarken TOLERANSLI: kucuk modeller kodun yazimini degistirir ("Musteri-01" -> "Müşteri-01", "MÜŞTERİ-01", "Ci-03"); gercek olcumde 2B model Turkcelestirdi
KOD_ESNEK = re.compile(r"\b(m[uü][sş]ter[iıİ]|c[iıİ]|tam|[iıİ]p|eposta|tel)-(\d{2,3})\b", re.IGNORECASE)
_ONEK = {"musteri": "Musteri", "ci": "CI", "tam": "TAM", "ip": "IP", "eposta": "EPOSTA", "tel": "TEL"}
# Unvandaki sirket eki ("A.Ş.", "Anonim Şirketi", "Ltd. Şti.", "Tic. ..."): kullanici sorusunda "Alfa Holding" yazinca "Alfa Holding A.Ş." bulunsun
SIRKET_EKI = re.compile(r"\s+(?:a\.?\s?ş\.?|anonim\s+şirketi|anonim\s+sirketi|ltd\.?(?:\s+şti\.?)?|limited\s+şirketi|tic\..*|ticaret.*)$", re.IGNORECASE)


def _kanonik_onek(ham: str) -> str | None:
    """'Müşteri' / 'MÜŞTERİ' / 'musteri' -> 'Musteri'; 'Ci' / 'cı' -> 'CI'. Tanimsiz yazim None (metin oldugu gibi kalir): re.IGNORECASE benzer karakterleri de eslestirir
    ('Muſteri' uzun s, Kelvin isareti ...), ASCII'ye indirgenince onek bulunamaz; bu yuzden model cikti metni asla KeyError ile yorumu dusurmez."""
    duz = unicodedata.normalize("NFD", ham.replace("ı", "i").replace("İ", "I")).encode("ascii", "ignore").decode().lower()
    return _ONEK.get(duz)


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
        kisa: dict[str, dict[tuple[str, int | str], str]] = defaultdict(dict)  # kisa ad -> {(tur, anahtar): tam unvan}
        for ad, tur, anahtar in adlar:
            if len(ad or "") < EN_KISA_AD:
                continue
            self._bilinen.setdefault(ad.lower(), (tur, anahtar, ad))
            alias = SIRKET_EKI.sub("", ad).strip()
            if alias != ad and len(alias) >= EN_KISA_AD:
                kisa[alias.lower()][(tur, anahtar)] = ad
        for alias, varliklar in kisa.items():
            if len(varliklar) == 1 and alias not in self._bilinen:  # belirsiz kisa ad (iki farkli varlik) eklenmez
                (tur, anahtar), tam_ad = next(iter(varliklar.items()))
                self._bilinen[alias] = (tur, anahtar, tam_ad)  # yanitta kisa adin degil TAM unvanin geri konmasi icin
        self._deseni = None

    def temizle(self, metin: object, azami: int = 400) -> str:
        """Veri (serbest metin): IP / e-posta / telefon silinir; takma modda bilinen adlar ve CI adlari kodlanir; sayi modunda metin gitmez."""
        return "" if self.mod == "sayi" else self._kodla(metin, azami, self.mod == "takma")

    def soru(self, metin: object, azami: int = 2000) -> str:
        """KULLANICI SORUSU: veri degil talimattir, sayi modunda da gider; ama adlar (gercek mod haric) ve IP / e-posta / telefon temizlenir."""
        return self._kodla(metin, azami, self.mod != "gercek")

    def maskele(self, metin: object) -> str:
        """METIN URETIMI (SLA ozeti, ceviri ...): modele giden metindeki IP / e-posta / telefon ve (gercek mod haric) adlar GERI DONUSUMLU kodlanir
        (IP-01, EPOSTA-01, TEL-01, Musteri-07, CI-12); bosluk ve satir sonlari korunur. Model kodlari yanitta aynen yazar, coz() gercek degerlerle geri koyar."""
        return self._kodla(metin, 10**9, self.mod != "gercek", geri=True)

    def _kodla(self, metin: object, azami: int, adlari_kodla: bool, geri: bool = False) -> str:
        s = str(metin or "")
        if geri:
            s = EPOSTA.sub(lambda g: self.kod("EPOSTA", g.group(0).lower(), g.group(0)), s)
            s = IP.sub(lambda g: self.kod("IP", g.group(0), g.group(0)), s)
            s = TELEFON.sub(lambda g: self.kod("TEL", " ".join(g.group(0).split()), g.group(0)), s)
        else:
            s = EPOSTA.sub("[e-posta]", s)
            s = IP.sub("[ip]", s)
            s = TELEFON.sub("[telefon]", s)
        if adlari_kodla:
            s = CI_ADI.sub(lambda g: self.kod("CI", g.group(0).lower(), g.group(0)), s)
            if self._bilinen:
                if self._deseni is None:
                    ad_lari = sorted(self._bilinen, key=len, reverse=True)
                    self._deseni = re.compile(r"(?<!\w)(" + "|".join(re.escape(a) for a in ad_lari) + r")(?!\w)", re.IGNORECASE)
                if geri:  # metin uretimi: yanitta metindeki yazilis aynen geri gelsin ("Alfa Holding" -> "Alfa Holding", unvan genisletilmez)
                    s = self._deseni.sub(lambda g: self.kod(*self._bilinen[g.group(1).lower()][:2], g.group(1)), s)
                else:
                    s = self._deseni.sub(lambda g: self.kod(*self._bilinen[g.group(1).lower()]), s)
        return s[:azami] if geri else " ".join(s.split())[:azami]

    # --- yanit -----------------------------------------------------------------------------------------------------------------
    def coz(self, metin: str) -> str:
        """Modelin yanitindaki kodlari gercek degerlerle degistirir (yalniz bu islemde gorulen, adi bilinen kodlar; digerleri oldugu gibi kalir).
        Kodun yazimi toleransli taninir (buyuk/kucuk harf, Turkce karakter: Müşteri-01, MÜŞTERİ-01, Ci-03)."""
        def degistir(g: re.Match[str]) -> str:
            onek = _kanonik_onek(g.group(1))
            return self._ad.get(f"{onek}-{g.group(2)}", g.group(0)) if onek else g.group(0)

        return KOD_ESNEK.sub(degistir, metin)

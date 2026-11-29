# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""SAKA agi gecidi (Anthropic Messages API uyumlu; arac cagirma destekli) istemcisi. Yeni bagimlilik yok (standart kutuphane).

Ayarlar (ortam degiskeni; anahtar koda / DB'ye / hata metnine YAZILMAZ):
  TAMLIFE_YZ_VERI_PAYLASIMI=izinli    kurumsal veri politikasi anahtari (ajan bu olmadan calismaz)
  TAMLIFE_YZ_SAKA_ADRES               agi gecidi adresi (https://...); /v1/messages eklenir
  TAMLIFE_YZ_SAKA_ANAHTAR             panel icin SAKA servis anahtari (kisisel anahtar canli serviste kullanilmaz)
  TAMLIFE_YZ_SAKA_CA                  (istege bagli) kurum kok sertifikasi .pem yolu
  TAMLIFE_YZ_AJAN_MODEL               (istege bagli) varsayilan claude-opus-5-5
  TAMLIFE_YZ_VERI_MODU                takma (varsayilan) | gercek | sayi  (bkz. takma.py)
Ag gecidi hatasi / zaman asimi kullaniciya sade metinle doner; anahtar degeri hicbir mesaja girmez.
"""

from __future__ import annotations

import json
import os
import ssl
import time
import urllib.error
import urllib.request
from typing import Any

from app.dil import m
from app.ortak import UygulamaHatasi

VARSAYILAN_MODEL = "claude-opus-5-5"
MODLAR = ("takma", "gercek", "sayi")
YENIDEN_DENEME = (429, 500, 502, 503, 529)
ANTHROPIC_SURUM = "2023-06-01"


def _ortam(ad: str) -> str:
    return (os.environ.get(ad) or "").strip()


def veri_modu() -> str:
    mod = _ortam("TAMLIFE_YZ_VERI_MODU").lower()
    return mod if mod in MODLAR else "takma"


def durum() -> dict[str, Any]:
    """Arayuze / MCP'ye: hazir mi, hangi model ve veri modu, eksik ayarlar (anahtar degeri ASLA donmez)."""
    eksik = []
    if _ortam("TAMLIFE_YZ_VERI_PAYLASIMI").lower() != "izinli":
        eksik.append("TAMLIFE_YZ_VERI_PAYLASIMI=izinli")
    if not _ortam("TAMLIFE_YZ_SAKA_ADRES"):
        eksik.append("TAMLIFE_YZ_SAKA_ADRES")
    if not _ortam("TAMLIFE_YZ_SAKA_ANAHTAR"):
        eksik.append("TAMLIFE_YZ_SAKA_ANAHTAR")
    hazir = not eksik
    return {"hazir": hazir, "model": (_ortam("TAMLIFE_YZ_AJAN_MODEL") or VARSAYILAN_MODEL) if hazir else None, "mod": veri_modu(), "eksik": eksik}


def _baglam() -> ssl.SSLContext:
    ca = _ortam("TAMLIFE_YZ_SAKA_CA")
    return ssl.create_default_context(cafile=ca) if ca else ssl.create_default_context()


def _gonder(adres: str, basliklar: dict[str, str], govde: bytes, zaman_asimi: float) -> dict[str, Any]:
    """Tek HTTP istegi (testlerde degistirilir). Basarisizlikta urllib hatalarini yukseltir."""
    istek = urllib.request.Request(adres, data=govde, method="POST", headers=basliklar)
    with urllib.request.urlopen(istek, timeout=zaman_asimi, context=_baglam()) as yanit:
        return json.loads(yanit.read().decode("utf-8"))


def mesaj(
    *, mesajlar: list[dict[str, Any]], sistem: str = "", araclar: list[dict[str, Any]] | None = None, max_tokens: int = 4000,
    zaman_asimi: float = 120.0, model: str | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Bir Messages API turu. Donus: API yaniti (content bloklari, stop_reason, usage). Hazir degilse 503; ag hatasinda 502."""
    d = durum()
    if not d["hazir"]:
        raise UygulamaHatasi(503, m("YZ ajanı kapalı: ", "The AI agent is disabled: ") + ", ".join(d["eksik"]) + m(" gerekli.", " required."))
    govde: dict[str, Any] = {"model": model or d["model"], "max_tokens": max_tokens, "messages": mesajlar}
    if sistem:
        govde["system"] = sistem
    if araclar:
        govde["tools"] = araclar
    ham = json.dumps(govde, ensure_ascii=False).encode("utf-8")
    anahtar = _ortam("TAMLIFE_YZ_SAKA_ANAHTAR")
    basliklar = {"content-type": "application/json", "x-api-key": anahtar, "authorization": f"Bearer {anahtar}", "anthropic-version": ANTHROPIC_SURUM}
    adres = _ortam("TAMLIFE_YZ_SAKA_ADRES").rstrip("/") + "/v1/messages"
    son: Exception | None = None
    for deneme in range(3):
        try:
            return _gonder(adres, basliklar, ham, zaman_asimi)
        except urllib.error.HTTPError as e:
            son = e
            if e.code not in YENIDEN_DENEME:
                break
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
            son = e
        time.sleep(1.5 * (deneme + 1))
    kod = getattr(son, "code", None)
    ipucu = m(" (kota / yoğunluk)", " (quota / load)") if kod in (429, 529) else ""
    raise UygulamaHatasi(502, m("YZ servisine ulaşılamadı", "Could not reach the AI service") + ipucu + m("; daha sonra tekrar deneyin.", "; try again later.")) from None

# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAMLIFE paneli - izinsiz kopyalanamaz, dagitilamaz.
"""Tek seferlik YZ metin uretimi (RCA cozum yorumu, Radar yorumu, aylik rapor SLA ozeti ve ceviri yedegi). Varsayilan KAPALI.

2026-11-29: bu cagrilar TAM analiz ajaniyla (app/yz) AYNI cekirdegi kullanir: YEREL YZ uygulamasi (app.yz.saglayici; llama.cpp server / Ollama /
LM Studio, OpenAI uyumlu uc) ve AYNI ayarlar (TAMLIFE_YZ_YEREL_ADRES, TAMLIFE_YZ_YEREL_MODEL; bkz. app/yz/saglayici.py). Disariya (bulut API) hicbir
veri gitmez, anahtar gerekmez; eski api.anthropic.com yolu ve ANTHROPIC_API_KEY / TAMLIFE_YZ_SAGLAYICI ayarlari KALKTI. Veri politikasi ajanla ayni:
modele giden metindeki IP / e-posta / telefon ve (gercek mod haric) musteri / CI / kisi adlari kodlanir, yanittaki kodlar yerelde gercek
degerlerle degistirilir (app.yz.takma.maskele / coz). Yeni bagimlilik yok (standart kutuphane).
"""

from __future__ import annotations

from typing import Any

from app.db import oturum
from app.dil import m
from app.ortak import UygulamaHatasi
from app.yz import araclar, saglayici

ZAMAN_ASIMI = 40
EN_COK_GRUP = 8


SENKRON_KAPALI = ("TAMLIFE_YZ_SENKRON=1",)


def durum() -> dict[str, Any]:
    """Arayuze: saglayici ve hazir olup olmadigi (anahtar degeri ASLA donmez). Kapaliyken saglayici 'yerlesik' (YZ'siz yerlesik ozet).
    Bu cagrilar istek yaniti bekledigi icin yavas donanimda (hizli mod) KAPALI sayilir (saglayici.senkron_izin): cagiranlar mevcut 'YZ kapali' yoluna duser
    (yerlesik ozet, ceviri kurulum ipucu); model yalniz YZ Analizi'nde arka planda calisir."""
    d = saglayici.durum()
    izin = saglayici.senkron_izin()
    hazir = d["hazir"] and izin
    return {"saglayici": d["saglayici"] if hazir else "yerlesik", "hazir": hazir, "model": d["model"] if hazir else None, "eksik": [*d["eksik"], *([] if izin else SENKRON_KAPALI)]}


def istem(gruplar: list[dict]) -> str:
    satirlar = [
        f"{i}. ({g['adet']} kayıt, %{g['oran']}) {str(g['kok_sebep'])[:300]}" for i, g in enumerate(gruplar[:EN_COK_GRUP], start=1)
    ]
    return (
        "Bir telekom hizmet yönetimi ekibinin kapatılmış alarm/talep/şikayet kayıtlarından çıkarılan en sık kök neden (RCA) grupları aşağıda.\n"
        "Bu gruplar için önceliklendirilmiş, uygulanabilir ve kalıcı çözüm önerileri yaz. Her grup için: olası ortak neden, kalıcı önlem, "
        "izleme/ölçüm önerisi. Kısa ve madde madde, Türkçe yaz. Müşteri veya lokasyon adı uydurma.\n\n" + "\n".join(satirlar)
    )


def yorumla(gruplar: list[dict]) -> str:
    if not gruplar:
        raise UygulamaHatasi(400, "Yorumlanacak kök neden kaydı yok.")
    return tamamla(istem(gruplar), max_tokens=1200)


def tamamla(icerik: str, *, sistem: str = "", max_tokens: int = 1200, zaman_asimi: int = ZAMAN_ASIMI, sinir: int = 6000) -> str:
    """Tek istek, duz metin yanit. Kapaliysa 503; anahtar degeri hicbir hata metnine girmez. Istek metni modele gitmeden maskelenir, yanit geri cozulur."""
    d = durum()
    if not d["hazir"]:
        raise UygulamaHatasi(503, m("YZ kapalı: ", "AI is disabled: ") + ", ".join(d["eksik"]) + m(" gerekli.", " required."))
    with oturum() as db:
        takma = araclar.takma_olustur(db, saglayici.veri_modu())
    yanit = saglayici.mesaj(mesajlar=[{"role": "user", "content": takma.maskele(icerik)}], sistem=sistem, max_tokens=max_tokens, zaman_asimi=zaman_asimi)
    metin = "".join(b.get("text", "") for b in yanit.get("content", []) if isinstance(b, dict) and b.get("type") == "text").strip()
    if not metin:
        raise UygulamaHatasi(502, m("YZ servisi boş yanıt döndürdü.", "The AI service returned an empty response."))
    return takma.coz(metin)[:sinir]

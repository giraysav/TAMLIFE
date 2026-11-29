# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""TAM analiz ajani: arac cagirma dongusu. Model panel verisini salt okunur araclarla (araclar.py) kendisi sorgular, sonuclara bakip yeni
sorular sorar, kanitiyla bulgu ve oneri yazar. Guvenlik ve sinirlar:
  * en cok EN_COK_TUR dongu, EN_COK_ARAC arac cagrisi, TAMLIFE_YZ_AJAN_SURE saniye (varsayilan 900; yerel model yavas olabilir); sinir dolarsa model aracsiz son rapor yazmaya zorlanir
  * model yalniz tanimli araclari cagirabilir; arac hatasi modele 'is_error' olarak doner, dongu dusmez
  * yanittaki kodlar (Musteri-07) yerelde gercek adla degistirilir (takma.coz); modele gercek ad gitmez (veri modu takma)
  * iz: her arac cagrisi (arac, girdi, sonuc ozeti, sure) kaydedilir; kullanici ajanin neye baktigini gorur ve denetim izi tutulur
Yanit bicimi sabittir (Ozet / Bulgular / Riskler / Oneriler / Eksik veri) ve rapor degil TAM'in ic kullanimi icindir (musteriye oneri yazilmaz).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.models import Customer
from app.session import Principal
from app.yz import araclar, saglayici

EN_COK_TUR = 12
EN_COK_ARAC = 30
MAX_TOKEN = 4000
SORU_SINIRI = 2000

SISTEM = """Sen TAMLIFE panelinin TAM (Teknik Hesap Yönetimi) analiz ajanısın. Turkcell kurumsal müşteri portföyünü yöneten TAM'lar için derin analiz yapar, kanıta dayalı öneri üretirsin. Türkçe, kısa ve doğrudan yaz.

Çalışma biçimin:
1. Önce soruyu ve kapsamı netleştir; gerekli veriyi araçlarla KENDİN topla. Tahmin etme, uydurma sayı yazma. Bir bulguyu tek veriye dayandırma: trend, kırılım ve karşılaştırmayı birlikte kontrol et.
2. Müşterilere yalnız araçların verdiği kodlarla (Musteri-07, CI-12, TAM-03) atıf yap; kodu kendin üretme. Gerçek ad görmezsin, kodları olduğu gibi yaz.
3. Her bulgunun yanına dayandığı sayıyı ve hangi araçtan geldiğini yaz. Veri yetersizse bunu açıkça söyle; araç hata verirse nedenini belirtip başka yoldan dene.
4. Nedensellik iddiasında dikkatli ol: "şundan olabilir, şunu doğrulamak gerekir" ayrımını yap. Kapasite modeli parametreleri ölçülmemiş varsayımdır; yön gösterir.
5. Araç çağrılarını gereksiz tekrarlama; bir turda birden fazla araç çağırabilirsin.

Nihai yanıt bu başlıklarla olmalı:
## Özet
(2-4 cümle: ana sonuç)
## Bulgular
(kanıtlı maddeler: sayı + kaynak araç)
## Riskler
(öncelik sırasıyla, olasılık/etki)
## Öneriler
(öncelikli eylemler: ne, kim yapar, hangi ölçütle izlenir)
## Eksik veri / belirsizlik
(analizi zayıflatan eksikler)

Bu analiz TAM'ın iç kullanımı içindir; müşteriye iletilecek metin değildir."""


class Iptal(Exception):
    """Kullanici analizi iptal etti."""


def _ozet(sonuc: dict[str, Any]) -> str:
    """Iz icin arac sonucunun kisa ozeti."""
    if "hata" in sonuc:
        return "hata: " + str(sonuc["hata"])[:120]
    for anahtar in ("satirlar", "ci", "donemler", "kategoriler", "olcumler", "en_eski_acik_kayitlar", "tamlar"):
        if isinstance(sonuc.get(anahtar), list):
            return f"{len(sonuc[anahtar])} satır"
    return f"{len(sonuc)} alan"


def _blok_metni(icerik: list[dict[str, Any]]) -> str:
    return "".join(b.get("text", "") for b in icerik if isinstance(b, dict) and b.get("type") == "text").strip()


def calistir(
    db: Session, user: Principal, soru: str, musteri_id: int | None = None, *,
    mesaj: Callable[..., dict[str, Any]] = saglayici.mesaj, ilerleme: Callable[[dict[str, Any]], None] | None = None,
    iptal: Callable[[], bool] | None = None, mod: str | None = None, bugun: date | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Analizi calistirir. Donus: {yanit (gercek adlarla), iz, kullanim {girdi_token, cikti_token, tur, arac}, sure_sn, model, durdu}.
    mesaj: Messages API turu (testlerde sahte); ilerleme: her iz kaydinda cagrilir; iptal: True donerse Iptal yukselir."""
    t0 = time.monotonic()
    sure_siniri = saglayici.ajan_suresi()
    mod = mod or saglayici.veri_modu()
    b = araclar.baglam_olustur(db, user, mod)
    kapsam = ""
    if musteri_id is not None:
        from app.musteri import servis as musteri_servis

        c = musteri_servis.musteri_getir(db, user, musteri_id)  # gorunmeyen kart 404
        cati = db.get(Customer, c.parent_id) if c.parent_id else c
        b.gorunur_cati().add(cati.id)
        kapsam = f"\nKapsam: bu müşteri üzerinde odaklan: {b.musteri_kodu(cati)}. Gerekirse portföyle karşılaştır."
    istem = f"Soru: {b.takma.soru(soru.strip(), SORU_SINIRI)}{kapsam}\nBugün: {(bugun or b.bugun).isoformat()}."
    mesajlar: list[dict[str, Any]] = [{"role": "user", "content": istem}]
    iz: list[dict[str, Any]] = []
    kullanim = {"girdi_token": 0, "cikti_token": 0, "tur": 0, "arac": 0}
    araclar_tanim = araclar.semalar()
    durdu = ""
    yanit = ""
    model = ""

    def kaydet(satir: dict[str, Any]) -> None:
        iz.append(satir)
        if ilerleme is not None:
            ilerleme(satir)

    for tur in range(EN_COK_TUR + 1):
        if iptal is not None and iptal():
            raise Iptal
        son_tur = tur == EN_COK_TUR or kullanim["arac"] >= EN_COK_ARAC or time.monotonic() - t0 > sure_siniri
        if son_tur and not durdu:
            durdu = "sinir"
            mesajlar.append({"role": "user", "content": "Araç ve süre sınırına ulaşıldı. Eldeki verilerle nihai raporu şimdi yaz; eksikleri 'Eksik veri' başlığında belirt."})
        r = mesaj(mesajlar=mesajlar, sistem=SISTEM, araclar=None if son_tur else araclar_tanim, max_tokens=MAX_TOKEN, zaman_asimi=max(30.0, sure_siniri - (time.monotonic() - t0)))
        kullanim["tur"] += 1
        kullanim["girdi_token"] += int((r.get("usage") or {}).get("input_tokens") or 0)
        kullanim["cikti_token"] += int((r.get("usage") or {}).get("output_tokens") or 0)
        model = str(r.get("model") or model)
        icerik = [bl for bl in (r.get("content") or []) if isinstance(bl, dict)]
        cagrilar = [bl for bl in icerik if bl.get("type") == "tool_use"]
        dusunce = _blok_metni(icerik)
        if dusunce and cagrilar:
            kaydet({"tur": "dusunce", "metin": b.takma.coz(dusunce)[:600]})
        if not cagrilar or son_tur:
            yanit = dusunce
            break
        mesajlar.append({"role": "assistant", "content": icerik})
        sonuclar = []
        for c in cagrilar:
            if iptal is not None and iptal():
                raise Iptal
            kullanim["arac"] += 1
            a0 = time.monotonic()
            sonuc = araclar.calistir(b, str(c.get("name")), c.get("input"))
            sure_ms = round((time.monotonic() - a0) * 1000)
            kaydet({"tur": "arac", "arac": c.get("name"), "girdi": b.takma.coz(json.dumps(c.get("input") or {}, ensure_ascii=False))[:300], "sonuc": _ozet(sonuc), "hata": "hata" in sonuc, "ms": sure_ms})
            sonuclar.append({"type": "tool_result", "tool_use_id": c.get("id"), "content": json.dumps(sonuc, ensure_ascii=False, default=str), "is_error": "hata" in sonuc})
        mesajlar.append({"role": "user", "content": sonuclar})
    return {
        "yanit": b.takma.coz(yanit) if yanit else "", "iz": iz, "kullanim": kullanim, "sure_sn": round(time.monotonic() - t0, 1),
        "model": model, "durdu": durdu, "mod": mod,
    }  # fmt: skip

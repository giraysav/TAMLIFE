# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""HIZLI ANALIZ (varsayilan mod; TAMLIFE_YZ_AJAN_MODU=hizli). 2026-11-29: bu sunucuda (4 vCPU, GPU yok, AVX yok) 2B model ~2 token/sn uretir; arac cagiran ajan
dongusu (10+ model turu) saatler surer. Bu yuzden is bolunur:
  1. KURAL TABANLI ANALIZ (bulgu.py): panel verisi salt okunur araclarla ve esiklerle ANINDA (1-3 sn) analiz edilir; model kapaliyken de calisir.
  2. YZ YORUMU (bu modul): bulgularin KISA ozeti (~300 token) yerel modele verilir; model 3-4 cumlelik yonetici yorumu ve ilk hafta adimlarini yazar.
     Dakikalar surer, arka planda calisir, rapor yorum gelmeden de okunur. Ayni bulgular icin yorum onbellekten gelir.
Veri kurali ajanla ayni: modele giden metin kodludur (Musteri-07, CI-12, TAM-03); adres baska makineyse adlar kodlanir, IP / e-posta / telefon her modda; yanitta kodlar yerelde
gercek adla degistirilir. Modelin yazdigi sayilardan bulgularda GECMEYENLER isaretlenir (kucuk modeller sayi uydurabilir).
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.models import Customer
from app.session import Principal
from app.yz import araclar, bulgu, saglayici
from app.yz.takma import Takma

YORUM_TOKEN = 160  # yavas CPU'da her cikti tokeni ~0,5 sn tutar (2B model, 4 vCPU, AVX yok): yorum kisa tutulur
ODAK_SINIRI = 300
ONBELLEK_TTL_SN = 6 * 3600
ONBELLEK_EN_COK = 64
SON_SURE_ADEDI = 5

YORUM_SISTEM = """Sen TAMLIFE panelinin TAM (Teknik Hesap Yönetimi) asistanısın. Sana kural tabanlı analizin bulguları verilir. Türkçe, kısa ve sade yaz.
Görevin: önce tek cümlede en kritik riski ve nedenini söyle; sonra ilk hafta yapılacak en fazla 3 adımı numaralı liste olarak yaz. Toplam en fazla 90 kelime.
Kurallar: yalnız verilen bulguları kullan; sayı, yüzde, ad ya da olgu uydurma. Bulgulardaki sayıları kendi cümlelerinde TEKRARLAMA (rapor onları zaten gösteriyor). Her cümlede tek bir bulguya değin; farklı bulguların sayılarını ya da konularını birleştirme. Müşteri kodlarını (Musteri-07, CI-12, TAM-03) olduğu gibi yaz. Müşteriye iletilecek metin yazma."""
# Denenen ve BIRAKILAN istem (2026-11-29, 2B model): sabit "En kritik risk: <..> / 1) <..>" kalibi -> model girdideki bulgu satirlarini aynen kopyaladi ve 160 token sinirinda kesildi.
# Serbest anlatim (yukaridaki) en iyisiydi: ~205 sn, ~80 token. 4 vCPU / AVX yok sunucuda model kalitesi sinirli; yorum bu yuzden istek uzerine ve uyari basligiyla verilir.

_SAYI = re.compile(r"\d+(?:[.,]\d+)?")
_ONBELLEK: dict[str, tuple[float, dict[str, Any]]] = {}
_KILIT = threading.Lock()
_son_sureler: deque[float] = deque(maxlen=SON_SURE_ADEDI)


@dataclass
class Rapor:
    sonuc: bulgu.Sonuc
    metin: str  # gercek adlarla, kullaniciya
    yorum_girdisi: str  # kodlu, modele
    takma: Takma

    @property
    def adimlar(self) -> list[dict[str, Any]]:
        return self.sonuc.adimlar

    @property
    def bulgu_sayisi(self) -> int:
        return len(self.sonuc.bulgular)


def analiz(db: Session, user: Principal, musteri_id: int | None, *, mod: str | None = None, bugun: date | None = None) -> Rapor:
    """Kural tabanli analiz: musteri_id verilirse o musteri, yoksa tum portfoy. Gorunmeyen kart 404 (varligi sizdirilmaz)."""
    b = araclar.baglam_olustur(db, user, mod or saglayici.veri_modu())
    if bugun is not None:
        b.bugun = bugun
    if musteri_id is None:
        s = bulgu.portfoy_analizi(b)
    else:
        from app.musteri import servis as musteri_servis

        c = musteri_servis.musteri_getir(db, user, musteri_id)
        cati = db.get(Customer, c.parent_id) if c.parent_id else c
        b.gorunur_cati().add(cati.id)
        s = bulgu.musteri_analizi(b, cati)
    return Rapor(sonuc=s, metin=b.takma.coz(bulgu.rapor_metni(s)), yorum_girdisi=bulgu.yorum_girdisi(s), takma=b.takma)


def _istem(r: Rapor, odak: str) -> str:
    odak = r.takma.soru(odak.strip(), ODAK_SINIRI) if odak.strip() else ""
    return (f"TAM'ın odak notu: {odak}\n\n" if odak else "") + "Kural tabanlı analiz bulguları:\n" + r.yorum_girdisi


def bilinmeyen_sayilar(yorum: str, kaynak: str) -> list[str]:
    """Yorumdaki, kaynakta (bulgular / istem) HIC gecmeyen sayilar. Liste numaralari ve tek haneli sayilar (1., 3 adim...) sayilmaz."""
    var = {s.replace(",", ".") for s in _SAYI.findall(kaynak)}
    gorulen: list[str] = []
    for s in _SAYI.findall(yorum):
        n = s.replace(",", ".")
        if (len(s) >= 2 or "." in n) and n not in var and s not in gorulen:
            gorulen.append(s)
    return gorulen


def _metin(r: dict[str, Any]) -> str:
    return "".join(b.get("text", "") for b in (r.get("content") or []) if isinstance(b, dict) and b.get("type") == "text").strip()


def _anahtar(istem: str, model: str) -> str:
    return hashlib.sha256(f"{model}\n{istem}".encode()).hexdigest()


def tahmin_sn() -> float | None:
    """Son yorumlarin ortanca suresi (arayuze 'tahmini sure'). Henuz olcum yoksa TAMLIFE_YZ_YORUM_TAHMIN_SN (ayarlanmissa; ornek: 4B modelde ~660) ya da None.
    Gercek olcum (2026-12-01, 4 vCPU / AVX yok): 2B ~205-260 sn, 4B ~660 sn."""
    with _KILIT:
        s = sorted(_son_sureler)
    if s:
        return s[len(s) // 2]
    try:
        v = float((os.environ.get("TAMLIFE_YZ_YORUM_TAHMIN_SN") or "").strip())
        return v if v > 0 else None
    except ValueError:
        return None


def onbellegi_temizle() -> None:
    with _KILIT:
        _ONBELLEK.clear()
        _son_sureler.clear()


def _sonuc(r: Rapor, ham: dict[str, Any], *, onbellek: bool, sure_sn: float) -> dict[str, Any]:
    """Onbellekteki / yeni HAM (kodlu) yorumdan kullaniciya giden sonuc. Ad cozumu (Musteri-01 -> gercek ad) HER ISTEKTE o istegin KENDI takma defteriyle yapilir."""
    return {"yorum": r.takma.coz(ham["ham"]) if ham["ham"] else "", "uyari": ham["uyari"], "model": ham["model"], "kullanim": ham["kullanim"], "onbellek": onbellek, "sure_sn": sure_sn}


def yorum(
    r: Rapor, odak: str = "", *, mesaj: Callable[..., dict[str, Any]] = saglayici.mesaj, zaman_asimi: float | None = None, iptal: Callable[[], bool] | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Modelden kisa yonetici yorumu. Donus: {yorum (gercek adlarla), uyari (bulgularda olmayan sayilar | ''), model, kullanim, onbellek, sure_sn}.
    ONBELLEK GIZLILIGI: anahtar KODLU girdidir ("Musteri-01 ..."); iki farkli musterinin kodlu bulgulari birebir ayniysa ayni yorum paylasilir. Bu yuzden onbellekte yalniz
    HAM (kodlu) metin durur; gercek ada cevirme her istekte istegin kendi defteriyle yapilir (aksi halde A musterisinin adi B'nin analizinde gorunurdu - gercek olcumde yakalandi).
    iptal: True donerse saglayici yeniden denemez (iptal edilen isin hayalet istegi yeni baslayan uygulamaya gitmesin)."""
    istem = _istem(r, odak)
    model = str(saglayici.durum().get("model") or "")
    anahtar = _anahtar(istem, model)
    simdi = time.monotonic()
    with _KILIT:
        for k in [k for k, (z, _) in _ONBELLEK.items() if simdi - z > ONBELLEK_TTL_SN]:
            del _ONBELLEK[k]
        hit = _ONBELLEK.get(anahtar)
    if hit is not None:
        return _sonuc(r, hit[1], onbellek=True, sure_sn=0.0)
    t0 = time.monotonic()
    yanit = mesaj(mesajlar=[{"role": "user", "content": istem}], sistem=YORUM_SISTEM, max_tokens=YORUM_TOKEN, zaman_asimi=zaman_asimi, iptal=iptal)
    metin = _metin(yanit)
    sure = round(time.monotonic() - t0, 1)
    if not metin:
        return _sonuc(r, {"ham": "", "uyari": "", "model": str(yanit.get("model") or model), "kullanim": {}}, onbellek=False, sure_sn=sure)
    kul = yanit.get("usage") or {}
    ham = {
        "ham": metin, "uyari": ", ".join(bilinmeyen_sayilar(metin, istem + YORUM_SISTEM)), "model": str(yanit.get("model") or model),
        "kullanim": {"girdi_token": int(kul.get("input_tokens") or 0), "cikti_token": int(kul.get("output_tokens") or 0)},
    }  # fmt: skip
    with _KILIT:
        if len(_ONBELLEK) >= ONBELLEK_EN_COK:
            _ONBELLEK.pop(next(iter(_ONBELLEK)))
        _ONBELLEK[anahtar] = (time.monotonic(), ham)
        _son_sureler.append(sure)
    return _sonuc(r, ham, onbellek=False, sure_sn=sure)

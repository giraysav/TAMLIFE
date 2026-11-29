# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""Ajan analizleri uzun surer (30-120 sn); bu yuzden istek beklemez: analiz arka plan is parcaciginda calisir, ilerleme (ajanin arac
cagrilari) canli okunur. Kullanici basina TEK etkin analiz, panel genelinde EN_COK_ETKIN eszamanli; biten is veritabanina yazilir
(yz_analiz) ve bellekten TTL sonra silinir. Is kaydi yalniz sureci ayakta tutan sunucu belleginde durur (panel <= 20 kullanici, tek surec).
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import musteri_alani
from app.db import oturum
from app.dil import m
from app.models import YzAnaliz
from app.ortak import UygulamaHatasi, simdi
from app.session import Principal
from app.yz import ajan, saglayici

KAYIT = logging.getLogger("tamlife.yz")
EN_COK_ETKIN = 4
TTL_SN = 3600


@dataclass
class Is:
    id: str
    kullanici: str
    customer_id: int | None
    soru: str
    durum: str = "calisiyor"  # calisiyor | tamam | hata | iptal
    iz: list[dict[str, Any]] = field(default_factory=list)
    yanit: str = ""
    hata: str = ""
    kullanim: dict[str, Any] = field(default_factory=dict)
    model: str = ""
    sure_sn: float = 0.0
    kayit_id: int | None = None
    baslangic: float = field(default_factory=time.monotonic)
    bitis: float | None = None
    iptal: threading.Event = field(default_factory=threading.Event)


_ISLER: dict[str, Is] = {}
_KILIT = threading.Lock()


def _temizle() -> None:
    sinir = time.monotonic() - TTL_SN
    for k in [k for k, i in _ISLER.items() if i.bitis is not None and i.bitis < sinir]:
        del _ISLER[k]


def sifirla() -> None:
    """Testler: bellekteki isleri atar."""
    with _KILIT:
        _ISLER.clear()


def baslat(user: Principal, soru: str, musteri_id: int | None, alan: str, *, hedef: Any = None) -> str:
    """Yeni analiz isi acar; is kimligi doner. Hazir degilse 503; kullanicinin etkin isi varsa 409; panel doluysa 429. hedef: testler (is govdesi)."""
    d = saglayici.durum()
    if not d["hazir"]:
        raise UygulamaHatasi(503, m("YZ ajanı kapalı: ", "The AI agent is disabled: ") + ", ".join(d["eksik"]) + m(" gerekli.", " required."))
    with _KILIT:
        _temizle()
        etkin = [i for i in _ISLER.values() if i.durum == "calisiyor"]
        if any(i.kullanici == user.username for i in etkin):
            raise UygulamaHatasi(409, m("Devam eden bir analiziniz var; bitmesini bekleyin ya da iptal edin.", "You already have an analysis running; wait for it or cancel it."))
        if len(etkin) >= EN_COK_ETKIN:
            raise UygulamaHatasi(429, m("Şu an çok sayıda analiz çalışıyor; birkaç dakika sonra deneyin.", "Too many analyses are running; try again in a few minutes."))
        i = Is(id=uuid.uuid4().hex[:12], kullanici=user.username, customer_id=musteri_id, soru=soru)
        _ISLER[i.id] = i
    threading.Thread(target=hedef or _kos, args=(i, user, alan), name=f"yz-{i.id}", daemon=True).start()
    return i.id


def _kaydet(i: Is, mod: str) -> None:
    with oturum() as db:
        satir = YzAnaliz(
            username=i.kullanici, customer_id=i.customer_id, question=i.soru, answer=i.yanit or i.hata, status=i.durum, trace=i.iz,
            usage=i.kullanim, model=i.model, mode=mod, duration_s=i.sure_sn, created_at=simdi(),
        )  # fmt: skip
        db.add(satir)
        db.commit()
        i.kayit_id = satir.id


def _kos(i: Is, user: Principal, alan: str) -> None:
    """Is parcacigi govdesi: kendi veritabani oturumu ve musteri alani baglami (istek baglami bu parcaciga tasinmaz)."""
    jeton = musteri_alani.ayarla(alan)
    mod = saglayici.veri_modu()
    try:
        with oturum() as db:
            r = ajan.calistir(db, user, i.soru, i.customer_id, ilerleme=i.iz.append, iptal=i.iptal.is_set)
        i.yanit, i.kullanim, i.model, i.sure_sn, mod = r["yanit"], {**r["kullanim"], "durdu": r["durdu"]}, r["model"], r["sure_sn"], r["mod"]
        i.durum = "tamam" if i.yanit else "hata"
        i.hata = "" if i.yanit else m("YZ boş yanıt döndürdü.", "The AI returned an empty answer.")
    except ajan.Iptal:
        i.durum, i.hata = "iptal", m("Analiz iptal edildi.", "The analysis was cancelled.")
    except UygulamaHatasi as e:
        i.durum, i.hata = "hata", e.mesaj
    except Exception:  # noqa: BLE001 - is parcacigi hicbir hatada sessiz olmez: kayit + sade mesaj
        KAYIT.exception("yz analizi beklenmeyen hata (is=%s)", i.id)  # ayrinti yalniz sunucu kaydinda; kullaniciya sade metin
        i.durum, i.hata = "hata", m("Analiz sırasında beklenmeyen bir hata oluştu.", "An unexpected error occurred during the analysis.")
    finally:
        musteri_alani.geri_al(jeton)
        i.sure_sn = i.sure_sn or round(time.monotonic() - i.baslangic, 1)
        i.bitis = time.monotonic()
        try:
            _kaydet(i, mod)
        except Exception:  # noqa: BLE001 - gecmis yazilamasa da kullanici sonucu gorur
            KAYIT.exception("yz analizi kaydedilemedi (is=%s)", i.id)


def _gorunur(i: Is, user: Principal) -> bool:
    return i.kullanici == user.username or user.is_admin


def oku(is_id: str, user: Principal, ilk: int = 0) -> dict[str, Any]:
    """Is durumu. ilk: bu siradan sonraki iz kayitlari (canli ilerleme; arayuz sayfalar). Baskasinin isi 404."""
    with _KILIT:
        i = _ISLER.get(is_id)
        if i is None or not _gorunur(i, user):
            raise UygulamaHatasi(404, m("Analiz bulunamadı.", "Analysis not found."))
        iz = list(i.iz)
        return {
            "id": i.id, "durum": i.durum, "iz": iz[max(0, ilk):], "iz_sayisi": len(iz), "yanit": i.yanit, "hata": i.hata, "kullanim": i.kullanim,
            "model": i.model, "gecen_sn": round((i.bitis or time.monotonic()) - i.baslangic, 1), "kayit_id": i.kayit_id,
        }  # fmt: skip


def iptal(is_id: str, user: Principal) -> bool:
    with _KILIT:
        i = _ISLER.get(is_id)
        if i is None or not _gorunur(i, user):
            raise UygulamaHatasi(404, m("Analiz bulunamadı.", "Analysis not found."))
        if i.durum != "calisiyor":
            return False
        i.iptal.set()
        return True


def gecmis(db: Session, user: Principal, adet: int = 30) -> list[dict[str, Any]]:
    """Biten analizlerin ozeti (kisi kendininkini, admin hepsini gorur), yeniden eskiye."""
    sorgu = select(YzAnaliz).order_by(YzAnaliz.created_at.desc()).limit(max(1, min(adet, 100)))
    if not user.is_admin:
        sorgu = sorgu.where(YzAnaliz.username == user.username)
    return [
        {"id": a.id, "kullanici": a.username, "musteri_id": a.customer_id, "soru": a.question[:200], "durum": a.status, "zaman": a.created_at.isoformat() if a.created_at else None,
         "sure_sn": a.duration_s, "arac": (a.usage or {}).get("arac", 0)}
        for a in db.scalars(sorgu)
    ]  # fmt: skip


def kayit_oku(db: Session, user: Principal, kayit_id: int) -> dict[str, Any]:
    a = db.get(YzAnaliz, kayit_id)
    if a is None or not (a.username == user.username or user.is_admin):
        raise UygulamaHatasi(404, m("Analiz bulunamadı.", "Analysis not found."))
    return {
        "id": a.id, "kullanici": a.username, "musteri_id": a.customer_id, "soru": a.question, "yanit": a.answer, "durum": a.status, "iz": a.trace,
        "kullanim": a.usage, "model": a.model, "mod": a.mode, "sure_sn": a.duration_s, "zaman": a.created_at.isoformat() if a.created_at else None,
    }  # fmt: skip

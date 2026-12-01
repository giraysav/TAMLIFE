# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAMLIFE paneli - izinsiz kopyalanamaz, dagitilamaz.
"""Log yonetimi: kalici denetim olaylari (audit_event), arama, CSV disa aktarim, aktif oturumlar.

Eski yaklasim (uretim): kisi basina ayri tablo (u_<id>). Burada TEK tablo + indeksli filtre; kisi/olay/sonuc/zaman suzulur. Agac TARIHE gore (gun dugumu).
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, func, literal_column, select
from sqlalchemy.orm import Session

from app import session as oturum
from app.models import AuditEvent
from app.ortak import iso, sayfa_bilgisi, simdi
from app.yonetim.kalici_yazici import yazici

CSV_AZAMI_SATIR = 5000


def kalici_yaz(satir: dict[str, str]) -> None:
    """audit_log.sink: olayi kuyruga alir (aninda doner); yazim arka planda (bkz. kalici_yazici)."""
    yazici(satir)


YEREL_FARK = timedelta(hours=3)  # Turkiye: UTC+3, yaz saati yok. Olaylar UTC saklanir; agacin gunu YEREL takvim gunudur (ekranda gorunen saatle ayni)


def _suz(*, aksiyon: str, sonuc: str, kullanici: str, modul: str, q: str, bas: datetime | None, bit: datetime | None, gun: datetime | None = None):
    sorgu = select(AuditEvent)
    if aksiyon.strip():
        sorgu = sorgu.where(AuditEvent.action.startswith(aksiyon.strip(), autoescape=True))
    if sonuc in ("allow", "deny"):
        sorgu = sorgu.where(AuditEvent.outcome == sonuc)
    if kullanici.strip():
        sorgu = sorgu.where(func.lower(AuditEvent.actor) == kullanici.strip().lower())
    if modul.strip():
        sorgu = sorgu.where(AuditEvent.module_key == modul.strip())
    if q.strip():
        sorgu = sorgu.where(func.lower(AuditEvent.detail).contains(q.strip().lower(), autoescape=True))
    if bas is not None:
        sorgu = sorgu.where(AuditEvent.at >= bas)
    if bit is not None:
        sorgu = sorgu.where(AuditEvent.at < bit)
    if gun is not None:  # agactaki gun dugumu: YEREL takvim gunu [gun 00:00, ertesi gun 00:00) = UTC'ye cevrilmis aralik
        sorgu = sorgu.where(AuditEvent.at >= gun - YEREL_FARK, AuditEvent.at < gun + timedelta(days=1) - YEREL_FARK)
    return sorgu


def tarih_oku(metin: str, *, gun_sonu: bool = False) -> datetime | None:
    """'YYYY-MM-DD' (UTC) -> datetime; bos ya da gecersizse None. gun_sonu: ertesi gunun baslangici (bitis dahil)."""
    try:
        gun = datetime.strptime(metin.strip(), "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError:
        return None
    return gun + timedelta(days=1) if gun_sonu else gun


def _satir(e: AuditEvent) -> dict[str, object]:
    return {
        "id": e.id,
        "zaman": iso(e.at),
        "kullanici": e.actor,
        "olay": e.action,
        "sonuc": e.outcome,
        "modul": e.module_key,
        "ayrinti": e.detail,
        "ip": e.ip or "",
    }


def _yerel_gun(db: Session, kolon):
    """Olay zamaninin YEREL (UTC+3) takvim gunu 'YYYY-MM-DD'. Bicim ve fark SQL'e gomulur (bagli parametre degil): GROUP BY ile SELECT ayni ifadeyi gorur."""
    if db.get_bind().dialect.name == "sqlite":
        return func.strftime(literal_column("'%Y-%m-%d'"), kolon, literal_column("'+3 hours'"))
    return func.to_char(kolon + YEREL_FARK, literal_column("'YYYY-MM-DD'"))


def gunler(db: Session, *, sayfa: int = 1, adet: int = 31, **filtre) -> dict[str, object]:
    """Denetim olaylarinin TARIHE gore agaci (2026-12-01 kullanici: 'kullanici bazli degil tarih bazli tree'). Ayni filtreler gecerli; gun basina olay / red / farkli kullanici
    sayisi ve ilk-son olay zamani. Olaylarin kendisi acilan dugumde /gunlukler?gun=YYYY-MM-DD ile sayfali gelir. Siralama: en yeni gun ustte."""
    yazici.bosalt(zorla=True)
    alt = _suz(**filtre).subquery()
    gun = _yerel_gun(db, alt.c.at).label("gun")
    gruplu = select(
        gun,
        func.count().label("olay"),
        func.sum(case((alt.c.outcome == "deny", 1), else_=0)).label("red"),
        func.count(func.distinct(func.lower(alt.c.actor))).label("kisi"),
        func.min(alt.c.at).label("ilk"),
        func.max(alt.c.at).label("son"),
    ).group_by(gun)
    toplam = db.scalar(select(func.count()).select_from(gruplu.subquery())) or 0
    sayfa, atla, adet = sayfa_bilgisi(sayfa, adet, toplam)
    satirlar = db.execute(gruplu.order_by(gun.desc()).offset(atla).limit(adet)).all()
    sonuc = [{"gun": s.gun, "olay": int(s.olay or 0), "red": int(s.red or 0), "kisi": int(s.kisi or 0), "ilk": iso(s.ilk), "son": iso(s.son)} for s in satirlar]
    return {"toplam": toplam, "sayfa": sayfa, "adet": adet, "gunler": sonuc}


def sorgula(db: Session, *, sayfa: int = 1, adet: int = 50, **filtre) -> dict[str, object]:
    yazici.bosalt(zorla=True)  # yonetici son olaylari gorsun
    sorgu = _suz(**filtre)
    toplam = db.scalar(select(func.count()).select_from(sorgu.subquery())) or 0
    sayfa, atla, adet = sayfa_bilgisi(sayfa, adet, toplam)
    satirlar = db.scalars(sorgu.order_by(AuditEvent.id.desc()).offset(atla).limit(adet)).all()
    return {"toplam": toplam, "sayfa": sayfa, "adet": adet, "satirlar": [_satir(e) for e in satirlar]}


def _hucre(deger: object) -> str:
    """CSV enjeksiyonu: Excel'in formul sayacagi baslangiclar kesme isaretiyle etkisizlestirilir."""
    metin = "" if deger is None else str(deger)
    return "'" + metin if metin[:1] in ("=", "+", "-", "@", "\t", "\r") else metin


def csv_uret(db: Session, **filtre) -> bytes:
    """Excel icin UTF-8 BOM'lu, ';' ayracli CSV (en yeni CSV_AZAMI_SATIR olay)."""
    yazici.bosalt(zorla=True)
    cikti = io.StringIO()
    csv_yazici = csv.writer(cikti, delimiter=";", lineterminator="\r\n")
    csv_yazici.writerow(["Zaman (UTC)", "Kullanıcı", "Olay", "Sonuç", "Modül", "Ayrıntı", "IP"])
    for e in db.scalars(_suz(**filtre).order_by(AuditEvent.id.desc()).limit(CSV_AZAMI_SATIR)):
        csv_yazici.writerow([_hucre(x) for x in (iso(e.at), e.actor, e.action, e.outcome, e.module_key, e.detail, e.ip)])
    return b"\xef\xbb\xbf" + cikti.getvalue().encode("utf-8")


def ozet(db: Session) -> dict[str, object]:
    yazici.bosalt()
    esik = simdi() - timedelta(hours=24)
    son24 = db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.at >= esik)) or 0
    red24 = db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.at >= esik, AuditEvent.outcome == "deny")) or 0
    toplam = db.scalar(select(func.count()).select_from(AuditEvent)) or 0
    return {"son_24s": son24, "red_24s": red24, "toplam": toplam}


def oturumlar() -> list[dict[str, object]]:
    return sorted(oturum.aktif_oturumlar(), key=lambda o: int(o["idle_s"]))  # type: ignore[call-overload]

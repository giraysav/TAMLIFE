# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""Ajanin ve MCP sunucusunun kullandigi SALT OKUNUR arac kayit defteri (tek kaynak). Kurallar:
  * hicbir arac yazmaz; kullanicinin gorebildigi kartlarla sinirlidir (gorunurluk.kart_gorur_mu); gorunmeyen kart "bulunamadi" doner
  * varliklar kodla anilir (Musteri-07, CI-12, TAM-03; takma.py); gercek ad yalniz 'gercek' veri modunda alan olarak eklenir
  * serbest metin takma.temizle'den gecer (IP / e-posta / telefon silinir, takma modda adlar kodlanir); sayi modunda metin yoktur
  * cikti boyutu sinirlidir (liste adetleri tavanli); ham kayit dokumu verilmez, ozet verilir
  * envanterden IP, SNMP, e-posta, VAN/LAN, kullanici adi alinmaz; kaynaga SELECT * atilmaz, yalniz gereken sutunlar secilir
"""

from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import gorunurluk, musteri_alani
from app.authz import yonetici_mi
from app.dil import m
from app.models import (
    AppUser,
    Customer,
    CustomerCiFlag,
    OnedeskRecord,
    Report,
    ReportCircuit,
    ReportCircuitData,
    ScoreDetail,
)
from app.musteri import erken_uyari
from app.ortak import UygulamaHatasi
from app.session import Principal
from app.yz.takma import Takma

TR = timezone(timedelta(hours=3))
KAYIT_TURLERI = ("alarm", "sikayet", "talep")
EN_COK_CIKTI_BAYT = 6000  # bir arac sonucunun azami JSON uzunlugu (yerel kucuk modelin baglamini sismirmemek icin)
DEVRE_EN_COK = 12  # devre_performansi tek cagrida en cok bu kadar devreyi degerlendirir (kalani sonuctaki devre_sayisi ile bildirilir)


class AracHatasi(Exception):
    """Modele 'is_error' sonucu olarak doner (mesaj kullaniciya ve modele gosterilebilir; sir / yol tasimaz)."""


@dataclass
class Baglam:
    db: Session
    user: Principal
    takma: Takma
    bugun: date = field(default_factory=lambda: datetime.now(TR).date())
    alan: str = field(default_factory=musteri_alani.secili)
    _gorunur: set[int] | None = field(default=None, init=False, repr=False)

    def gorunur_cati(self) -> set[int]:
        """Kullanicinin gorebildigi CATI musteri kimlikleri (alan + gorunurluk)."""
        if self._gorunur is None:
            kosul = gorunurluk.kart_suzgeci(self.db, self.user, self.alan)
            sorgu = select(Customer.id).where(Customer.parent_id.is_(None))
            if kosul is not None:
                sorgu = sorgu.where(kosul)
            self._gorunur = set(self.db.scalars(sorgu))
        return self._gorunur

    def musteri(self, kod: object) -> Customer:
        """Arac girdisindeki Musteri-NN kodu -> gorunur cati kart. Bilinmeyen / gorunmeyen kod AracHatasi (varlik sizdirilmaz)."""
        kimlik = self.takma.kimlik(str(kod))
        if kimlik is None or kimlik not in self.gorunur_cati():
            raise AracHatasi(f"'{str(kod)[:30]}' kodlu müşteri bulunamadı; kodu bir liste aracından alın.")
        c = self.db.get(Customer, kimlik)
        if c is None:
            raise AracHatasi("Müşteri bulunamadı.")
        return c

    def aile(self, cati: Customer) -> list[int]:
        return [cati.id, *self.db.scalars(select(Customer.id).where(Customer.parent_id == cati.id))]

    def musteri_kodu(self, c: Customer) -> str:
        return self.takma.kod("Musteri", c.id, c.name or "")

    def tam_kodu(self, tam: AppUser | None) -> str | None:
        return self.takma.kod("TAM", tam.id, tam.display_name or tam.username) if tam is not None else None


# --- ortak yardimcilar -----------------------------------------------------------------------------------------------------------
def _yerel(an: datetime | None) -> datetime | None:
    if an is None:
        return None
    return (an if an.tzinfo else an.replace(tzinfo=UTC)).astimezone(TR)


def _saat(a: datetime | None, b: datetime | None) -> float | None:
    if a is None or b is None:
        return None
    a, b = (x if x.tzinfo else x.replace(tzinfo=UTC) for x in (a, b))
    return (b - a).total_seconds() / 3600


def _kisalt(liste: list, adet: int, tavan: int) -> list:
    return liste[: max(1, min(int(adet or tavan), tavan))]


def _sayi(v: object, varsayilan: int, alt: int, ust: int) -> int:
    try:
        return max(alt, min(int(v), ust))  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return varsayilan


def _tur(v: object) -> str:
    if v not in KAYIT_TURLERI:
        raise AracHatasi("tur: alarm, sikayet ya da talep olmalı.")
    return str(v)


def _kayit_satirlari(b: Baglam, ids: list[int], tur: str, gun: int, *, bas: datetime | None = None, kapananlar: bool = False) -> list[tuple]:
    """(acilis, kapanis, durum, lokasyon, kategori) - son `gun` gun icinde acilanlar + hala acik olanlar. Yalniz gereken sutunlar.
    kapananlar: pencere ONCESI acilip pencere ICINDE kapananlar da gelir (trend: eski kayitlari temizlemek 'kapanan' sayisina yansisin). bas: pencere baslangici (verilmezse simdi - gun)."""
    bas = bas or datetime.now(UTC) - timedelta(days=gun)
    sorgu = select(OnedeskRecord.opened_at, OnedeskRecord.closed_at, OnedeskRecord.status, OnedeskRecord.location, OnedeskRecord.category).where(
        OnedeskRecord.customer_id.in_(ids), OnedeskRecord.kind == tur
    )
    kosul = (OnedeskRecord.opened_at >= bas) | (OnedeskRecord.status == "open")
    if kapananlar:
        kosul = kosul | (OnedeskRecord.closed_at >= bas)
    return list(b.db.execute(sorgu.where(kosul)))


def _uyari_metni(b: Baglam, u: dict | None) -> dict[str, Any]:
    if not u:
        return {"puan": 0, "seviye": "normal", "nedenler": []}
    return {"puan": u["puan"], "seviye": u["seviye"], "nedenler": [b.takma.temizle(n.get("metin", ""), 160) for n in u.get("nedenler", [])][:6]}


# --- araclar ---------------------------------------------------------------------------------------------------------------------
def portfoy_ozeti(b: Baglam, g: dict) -> dict:
    ids = b.gorunur_cati()
    if not ids:
        return {"musteri": 0}
    cati = list(b.db.scalars(select(Customer).where(Customer.id.in_(ids))))
    uyari = erken_uyari.tumu(b.db)
    skorlar = [c.score for c in cati if c.score]
    sayac = lambda a: sum(getattr(c, a) or 0 for c in cati)
    riskli = sorted(((uyari.get(c.id) or {}).get("puan", 0), c.id, c) for c in cati)
    return {
        "musteri": len(cati), "segment": dict(Counter(c.segment or "—" for c in cati)),
        "ortalama_skor": round(statistics.fmean(skorlar), 1) if skorlar else None,
        "acik": {"alarm": sayac("alarm_count"), "sikayet": sayac("complaint_count"), "talep": sayac("request_count")},
        "kapanan_bu_yil": {"alarm": sayac("alarm_closed_count"), "sikayet": sayac("complaint_closed_count"), "talep": sayac("request_closed_count")},
        "erken_uyari": dict(Counter((uyari.get(c.id) or {}).get("seviye", "normal") for c in cati)),
        "en_riskli": [{"musteri": b.musteri_kodu(c), "puan": p, "seviye": (uyari.get(c.id) or {}).get("seviye", "normal")} for p, _cid, c in reversed(riskli[-5:]) if p > 0],
    }  # fmt: skip


def musteri_listesi(b: Baglam, g: dict) -> dict:
    sirala = g.get("sirala") if g.get("sirala") in ("risk", "alarm", "sikayet", "talep", "skor") else "risk"
    adet = _sayi(g.get("adet"), 10, 1, 25)
    ids = b.gorunur_cati()
    cati = list(b.db.scalars(select(Customer).where(Customer.id.in_(ids)))) if ids else []
    if g.get("segment"):
        cati = [c for c in cati if (c.segment or "").upper() == str(g["segment"]).upper()]
    uyari = erken_uyari.tumu(b.db)
    anahtar = {
        "risk": lambda c: (uyari.get(c.id) or {}).get("puan", 0), "alarm": lambda c: c.alarm_count or 0, "sikayet": lambda c: c.complaint_count or 0,
        "talep": lambda c: c.request_count or 0, "skor": lambda c: c.score or 0,
    }[sirala]  # fmt: skip
    tamlar = {u.id: u for u in b.db.scalars(select(AppUser).where(AppUser.id.in_({c.owner_id for c in cati if c.owner_id})))}
    satirlar = []
    for c in sorted(cati, key=anahtar, reverse=True)[:adet]:
        kod = b.musteri_kodu(c)
        u = uyari.get(c.id) or {}
        satirlar.append({
            "musteri": kod, **b.takma.goster(kod), "segment": c.segment or "", "sektor": c.sector or "", "tam": b.tam_kodu(tamlar.get(c.owner_id)),
            "skor": round(c.score or 0, 1) or None, "acik": {"alarm": c.alarm_count or 0, "sikayet": c.complaint_count or 0, "talep": c.request_count or 0},
            "risk": {"puan": u.get("puan", 0), "seviye": u.get("seviye", "normal")},
        })  # fmt: skip
    return {"sirala": sirala, "toplam_musteri": len(cati), "satirlar": satirlar}


def musteri_detayi(b: Baglam, g: dict) -> dict:
    c = b.musteri(g.get("musteri"))
    aile = b.aile(c)
    kod = b.musteri_kodu(c)
    tam = b.db.get(AppUser, c.owner_id) if c.owner_id else None
    detay = b.db.get(ScoreDetail, c.id)
    kriterler = [{"baslik": str(k.get("baslik", ""))[:60], "puan": k.get("puan"), "agirlik": k.get("agirlik"), "deger": k.get("deger") if isinstance(k.get("deger"), (int, float)) else None}
                 for k in (detay.detail if detay and isinstance(detay.detail, list) else [])]  # fmt: skip
    raporlar = list(b.db.execute(select(Report.report_year, Report.report_month, Report.is_submitted).where(Report.customer_id.in_(aile)).order_by(Report.report_year.desc(), Report.report_month.desc()).limit(6)))
    uyari = erken_uyari.tumu(b.db).get(c.id)
    kritik_ci = b.db.scalar(select(func.count()).select_from(CustomerCiFlag).where(CustomerCiFlag.customer_id.in_(aile), CustomerCiFlag.critical.is_(True)))
    return {
        "musteri": kod, **b.takma.goster(kod), "segment": c.segment or "", "sektor": c.sector or "", "tam": b.tam_kodu(tam), "istirak_sayisi": len(aile) - 1,
        "skor": round(c.score or 0, 1) or None, "skor_kriterleri": kriterler, "kritik_ci_sayisi": kritik_ci or 0,
        "acik": {"alarm": c.alarm_count or 0, "sikayet": c.complaint_count or 0, "talep": c.request_count or 0},
        "kapanan_bu_yil": {"alarm": c.alarm_closed_count or 0, "sikayet": c.complaint_closed_count or 0, "talep": c.request_closed_count or 0},
        "erken_uyari": _uyari_metni(b, uyari), "rapor_muaf": bool(c.report_exempt),
        "son_raporlar": [{"donem": f"{y}-{a:02d}", "gonderildi": bool(s)} for y, a, s in raporlar],
    }  # fmt: skip


def kayit_trendi(b: Baglam, g: dict) -> dict:
    c = b.musteri(g.get("musteri"))
    tur = _tur(g.get("tur"))
    periyot = "hafta" if g.get("periyot") == "hafta" else "ay"
    adet = _sayi(g.get("adet"), 6 if periyot == "ay" else 12, 2, 26)
    gun = adet * (7 if periyot == "hafta" else 31) + 7
    kovalar: dict[str, dict[str, Any]] = defaultdict(lambda: {"acilan": 0, "kapanan": 0, "mesai_disi": 0, "sure": []})
    bas = datetime.now(UTC) - timedelta(days=gun)

    def anahtar(an: datetime) -> str:
        return f"{an.year}-{an.month:02d}" if periyot == "ay" else (an.date() - timedelta(days=an.weekday())).isoformat()

    for acilis, kapanis, _durum, _lok, _kat in _kayit_satirlari(b, b.aile(c), tur, gun, bas=bas, kapananlar=True):
        a = _yerel(acilis)
        if a is None:
            continue
        if a >= bas.astimezone(TR):  # pencere ICINDE acilan: acilan / mesai disi / kapanma suresi acildigi doneme yazilir
            k = kovalar[anahtar(a)]
            k["acilan"] += 1
            k["mesai_disi"] += 1 if a.weekday() >= 5 or not 9 <= a.hour < 17 else 0
            if (s := _saat(acilis, kapanis)) is not None and s >= 0:
                k["sure"].append(s)
        if (s := _saat(acilis, kapanis)) is not None and s >= 0 and (kv := _yerel(kapanis)) is not None:
            kovalar[anahtar(kv)]["kapanan"] += 1  # pencere oncesi acilip simdi kapananlar da (eski kayitlari temizlemek birikim gibi gorunmesin)
    donemler = sorted(kovalar)[-adet:]
    return {
        "musteri": b.musteri_kodu(c), "tur": tur, "periyot": periyot,
        "donemler": [{"donem": d, "acilan": kovalar[d]["acilan"], "kapanan": kovalar[d]["kapanan"],
                      "mesai_disi_oran": round(kovalar[d]["mesai_disi"] / kovalar[d]["acilan"], 2) if kovalar[d]["acilan"] else None,
                      "ort_kapanma_saat": round(statistics.fmean(kovalar[d]["sure"]), 1) if kovalar[d]["sure"] else None} for d in donemler],
        "not": "Son dönem tamamlanmamış olabilir; kapanan, kaydın kapandığı döneme yazılır.",
    }  # fmt: skip


def ci_kirilimi(b: Baglam, g: dict) -> dict:
    c = b.musteri(g.get("musteri"))
    tur = _tur(g.get("tur"))
    adet = _sayi(g.get("adet"), 8, 1, 15)
    satirlar = _kayit_satirlari(b, b.aile(c), tur, 180)
    ci: dict[str, dict[str, Any]] = defaultdict(lambda: {"adet": 0, "acik": 0, "sure": [], "kategori": Counter()})
    for acilis, kapanis, durum, lok, kat in satirlar:
        k = ci[lok or "—"]
        k["adet"] += 1
        k["acik"] += 1 if durum == "open" else 0
        k["kategori"][b.takma.temizle(kat, 60)] += 1
        if (s := _saat(acilis, kapanis)) is not None and s >= 0:
            k["sure"].append(s)
    en = sorted(ci.items(), key=lambda kv: -kv[1]["adet"])[:adet]
    toplam = sum(v["adet"] for v in ci.values())
    return {
        "musteri": b.musteri_kodu(c), "tur": tur, "pencere_gun": 180, "toplam_kayit": toplam, "farkli_ci": sum(1 for k in ci if k != "—"),  # konumu bos kayitlar ('—') CI sayilmaz
        "ci": [{"ci": b.takma.kod("CI", lok.lower(), lok) if lok != "—" else "—", "adet": v["adet"], "pay": round(v["adet"] / toplam, 3) if toplam else 0, "acik": v["acik"],
                "ort_kapanma_saat": round(statistics.fmean(v["sure"]), 1) if v["sure"] else None, "en_sik_kategori": (v["kategori"].most_common(1) or [("", 0)])[0][0]} for lok, v in en],
    }  # fmt: skip


def kategori_dagilimi(b: Baglam, g: dict) -> dict:
    c = b.musteri(g.get("musteri"))
    tur = _tur(g.get("tur"))
    adet = _sayi(g.get("adet"), 8, 1, 15)
    satirlar = _kayit_satirlari(b, b.aile(c), tur, 180)
    sayac: Counter[str] = Counter(b.takma.temizle(kat or "—", 80) for _a, _k, _d, _l, kat in satirlar)
    toplam = sum(sayac.values())
    return {"musteri": b.musteri_kodu(c), "tur": tur, "pencere_gun": 180, "toplam_kayit": toplam,
            "kategoriler": [{"kategori": k, "adet": n, "pay": round(n / toplam, 3)} for k, n in sayac.most_common(adet)]}  # fmt: skip


def acik_kayitlar(b: Baglam, g: dict) -> dict:
    c = b.musteri(g.get("musteri"))
    adet = _sayi(g.get("adet"), 10, 1, 15)
    turler = [_tur(g["tur"])] if g.get("tur") else list(KAYIT_TURLERI)
    simdi = datetime.now(UTC)
    sorgu = (
        select(OnedeskRecord.kind, OnedeskRecord.opened_at, OnedeskRecord.category, OnedeskRecord.location)
        .where(OnedeskRecord.customer_id.in_(b.aile(c)), OnedeskRecord.status == "open", OnedeskRecord.kind.in_(turler))
        .order_by(OnedeskRecord.opened_at.asc()).limit(adet)
    )  # fmt: skip
    satirlar = []
    for tur, acilis, kat, lok in b.db.execute(sorgu):
        yas = _saat(acilis, simdi)
        satirlar.append({"tur": tur, "yas_gun": round(yas / 24, 1) if yas is not None else None, "kategori": b.takma.temizle(kat, 80), "ci": b.takma.kod("CI", lok.lower(), lok) if lok else None})
    sayim = select(OnedeskRecord.kind, func.count()).where(OnedeskRecord.customer_id.in_(b.aile(c)), OnedeskRecord.status == "open", OnedeskRecord.kind.in_(turler)).group_by(OnedeskRecord.kind)
    toplam = {tur: n for tur, n in b.db.execute(sayim)}  # dict(sonuc) calismaz: Result'i esleme sanar
    return {"musteri": b.musteri_kodu(c), "toplam_acik": {t: int(toplam.get(t, 0)) for t in turler}, "en_eski_acik_kayitlar": satirlar}  # toplam: ailenin (cati + istirakler) acik kayit sayisi


def erken_uyari_listesi(b: Baglam, g: dict) -> dict:
    adet = _sayi(g.get("adet"), 10, 1, 15)
    ids = b.gorunur_cati()
    uyari = erken_uyari.tumu(b.db)
    sirali = sorted(((u["puan"], cid) for cid, u in uyari.items() if cid in ids and u.get("puan", 0) > 0), reverse=True)[:adet]
    musteriler = {c.id: c for c in b.db.scalars(select(Customer).where(Customer.id.in_([cid for _, cid in sirali])))} if sirali else {}
    return {"pencere_gun": erken_uyari.PENCERE_GUN, "satirlar": [{"musteri": b.musteri_kodu(musteriler[cid]), **_uyari_metni(b, uyari[cid])} for _, cid in sirali if cid in musteriler]}


def ekip_yuku(b: Baglam, g: dict) -> dict:
    from app.skor import kapasite

    r = kapasite.hesapla(b.db)
    tamlar = r["tamlar"]
    if not yonetici_mi(b.user):  # personel yalniz kendi satirini gorur
        uid = b.db.scalar(select(AppUser.id).where(AppUser.username == b.user.username))
        tamlar = [t for t in tamlar if t["id"] == uid]
    adlar = {u.id: u for u in b.db.scalars(select(AppUser).where(AppUser.id.in_([t["id"] for t in tamlar])))} if tamlar else {}
    o = r["ozet"]
    return {
        "ay": r["donem"]["tarih"][:7], "not": "Kapasite modeli demo parametreleriyle (ölçülmemiş varsayımlar); yön gösterir, kesin yük değildir.",
        "ekip": {"tam": o["tam"], "musteri": o["musteri"], "doluluk": o["ekip_doluluk"], "mesai_disi_pay": o["mesai_disi_pay"], "beklenen_eskalasyon_ay": o["esk_adet"]} if yonetici_mi(b.user) else None,
        "tamlar": [{"tam": b.tam_kodu(adlar.get(t["id"])), "musteri": t["musteri"], "doluluk": t["doluluk"], "durum": t["durum"], "mesai_disi_saat_ay": t["mesai_disi"],
                    "beklenen_eskalasyon_ay": t["esk_adet"], "kritik_yuksek_musteri": t["kritiklikler"]["kritik"] + t["kritiklikler"]["yuksek"]} for t in tamlar],
    }  # fmt: skip


def devre_performansi(b: Baglam, g: dict) -> dict:
    c = b.musteri(g.get("musteri"))
    devreler = list(b.db.execute(select(ReportCircuit.ciname).where(ReportCircuit.customer_id.in_(b.aile(c)))))
    satirlar = []
    for (ciname,) in devreler[:DEVRE_EN_COK]:  # fazlasi degerlendirilmez; devre_sayisi toplami bildirir (kural motoru 'eksik veri'ye yazar)
        son = b.db.execute(select(ReportCircuitData.year, ReportCircuitData.month, ReportCircuitData.summary).where(ReportCircuitData.ciname == ciname).order_by(ReportCircuitData.year.desc(), ReportCircuitData.month.desc()).limit(2)).all()
        for y, a, ozet in son:
            ozet = ozet or {}
            satirlar.append({"ci": b.takma.kod("CI", ciname.lower(), ciname), "donem": f"{y}-{a:02d}", "erisilebilirlik": ozet.get("erisilebilirlik"),
                             "gecikme_ms": round(ozet["gecikme"] * 1000, 2) if ozet.get("gecikme") is not None else None,
                             "jitter_ms": round(ozet["jitter"] * 1000, 2) if ozet.get("jitter") is not None else None, "paket_kaybi": ozet.get("kayip"), "olcum_saati": ozet.get("saat")})  # fmt: skip
    return {"musteri": b.musteri_kodu(c), "devre_sayisi": len(devreler), "olcumler": satirlar}


# --- kayit defteri ---------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Arac:
    ad: str
    aciklama: str
    sema: dict[str, Any]
    calistir: Callable[[Baglam, dict], dict]


def _sema(ozellikler: dict[str, Any] | None = None, zorunlu: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"type": "object", "properties": ozellikler or {}, "required": list(zorunlu), "additionalProperties": False}


_MUSTERI = {"type": "string", "description": "Müşteri kodu (ör. Musteri-07); portfoy_ozeti / musteri_listesi / erken_uyari_listesi sonuçlarından alınır."}
_TUR = {"type": "string", "enum": list(KAYIT_TURLERI), "description": "Kayıt türü."}
_ADET = {"type": "integer", "description": "Satır sayısı (üst sınırı aracın kendisi uygular)."}

ARACLAR: dict[str, Arac] = {
    a.ad: a
    for a in (
        Arac("portfoy_ozeti", "Görebildiğin müşteri portföyünün genel özeti: müşteri sayısı, segment dağılımı, ortalama skor, açık ve bu yıl kapanan alarm/şikayet/talep, erken uyarı seviyeleri, en riskli 5 müşteri. Analize buradan başla.", _sema(), portfoy_ozeti),
        Arac("musteri_listesi", "Müşterileri bir ölçüte göre sıralı listeler (risk, alarm, sikayet, talep, skor): kod, segment, sektör, TAM kodu, skor, açık kayıtlar, erken uyarı.", _sema({"sirala": {"type": "string", "enum": ["risk", "alarm", "sikayet", "talep", "skor"]}, "adet": _ADET, "segment": {"type": "string"}}), musteri_listesi),
        Arac("musteri_detayi", "Tek müşterinin kimliği, skor kriter dökümü, kritik CI sayısı, açık/kapanan sayaçları, erken uyarı nedenleri ve son 6 ayın rapor durumu.", _sema({"musteri": _MUSTERI}, ("musteri",)), musteri_detayi),
        Arac("kayit_trendi", "Müşterinin alarm/şikayet/talep kayıtlarının hafta ya da ay bazında açılan, kapanan, mesai dışı oranı ve ortalama kapanma süresi trendi.", _sema({"musteri": _MUSTERI, "tur": _TUR, "periyot": {"type": "string", "enum": ["hafta", "ay"]}, "adet": _ADET}, ("musteri", "tur")), kayit_trendi),
        Arac("ci_kirilimi", "Müşterinin kayıtlarını CI (devre/cihaz) bazında kırar: en çok kayıt üreten CI'lar, payları, açık sayısı, ortalama kapanma süresi, en sık kategori (son 180 gün). Tekrarlayan arıza ve yoğunlaşma tespiti için.", _sema({"musteri": _MUSTERI, "tur": _TUR, "adet": _ADET}, ("musteri", "tur")), ci_kirilimi),
        Arac("kategori_dagilimi", "Müşterinin kayıtlarının kategori dağılımı (son 180 gün): hangi sorun türleri baskın.", _sema({"musteri": _MUSTERI, "tur": _TUR, "adet": _ADET}, ("musteri", "tur")), kategori_dagilimi),
        Arac("acik_kayitlar", "Müşterinin en eski açık kayıtları (yaş gün, kategori, CI) ve türe göre toplam açık kayıt sayısı. Bekleyen ve unutulmuş işleri bulmak için.", _sema({"musteri": _MUSTERI, "tur": _TUR, "adet": _ADET}, ("musteri",)), acik_kayitlar),
        Arac("erken_uyari_listesi", "Erken uyarı puanı olan müşteriler ve nedenleri (alarm ivmesi, yeni şikayet, bekleyen kayıt, tekrar eden arıza, devre kalitesi).", _sema({"adet": _ADET}), erken_uyari_listesi),
        Arac("ekip_yuku", "TAM'ların kapasite modeli doluluğu: müşteri sayısı, doluluk, mesai dışı saat, beklenen eskalasyon, kritik/yüksek müşteri sayısı. Personel yalnız kendi satırını görür.", _sema(), ekip_yuku),
        Arac("devre_performansi", "Müşterinin raporlanan devrelerinin son iki aylık erişilebilirlik, gecikme, jitter ve paket kaybı özeti.", _sema({"musteri": _MUSTERI}, ("musteri",)), devre_performansi),
    )
}


def semalar() -> list[dict[str, Any]]:
    """Anthropic / MCP arac tanimlari."""
    return [{"name": a.ad, "description": a.aciklama, "input_schema": a.sema} for a in ARACLAR.values()]


def takma_olustur(db: Session, mod: str) -> Takma:
    """Yeni takma ad defteri: serbest metinde aranacak bilinen adlar (musteri ve kisi adlari) yuklenir. Ajan ve metin uretimi (onedesk.yz) kullanir."""
    takma = Takma(mod)
    if mod != "gercek":
        adlar: list[tuple[str, str, int | str]] = []
        for cid, ust, ad in db.execute(select(Customer.id, Customer.parent_id, Customer.name)):
            if ad:
                adlar.append((ad, "Musteri", ust or cid))
        for uid, gorunen in db.execute(select(AppUser.id, AppUser.display_name)):
            if gorunen:
                adlar.append((gorunen, "TAM", uid))
        takma.bilinenler(adlar)
    return takma


def baglam_olustur(db: Session, user: Principal, mod: str) -> Baglam:
    """Yeni analiz baglami: takma ad defteri + salt okunur araclarin kullanacagi oturum ve kullanici."""
    return Baglam(db=db, user=user, takma=takma_olustur(db, mod))


def analiz_cati(db: Session, user: Principal, musteri_id: int) -> Customer:
    """Kullanicinin sectigi kartin analiz hedefi olan CATI karti. Araclar cati + istirakleri BIRLIKTE okur; bu yuzden:
      * secilen kart gorunmuyorsa 404 (musteri_getir; varligi sizdirilmaz);
      * istirak secildiyse hedef catisidir, ama yalniz catisi da kullaniciya gorunuyorsa (sahibi, yonetici, modul sorumlusu). Catisi baskasinin ise (yalniz istirak
        sizin: cati kullaniciya 'cerceve' olarak gorunur) catiyi zorla gorunur kilmak ailenin DIGER istiraklerinin (baskasinin) verisini analize sokardi: 403."""
    from app.musteri import servis as musteri_servis

    c = musteri_servis.musteri_getir(db, user, musteri_id)
    if not c.parent_id:
        return c
    cati = db.get(Customer, c.parent_id)
    if cati is None or not gorunurluk.kart_gorur_mu(db, user, cati):
        raise UygulamaHatasi(403, m(
            "Bu iştirakin bağlı olduğu çatı müşteriyi görme yetkiniz yok; analiz çatı müşteri düzeyinde yapılır.",
            "You are not authorised to view the parent customer of this subsidiary; the analysis is done at parent-customer level.",
        ))  # fmt: skip
    return cati


def ozet(sonuc: dict[str, Any]) -> str:
    """Iz icin arac sonucunun kisa ozeti (ajan ve kural tabanli analiz ortak kullanir)."""
    if "hata" in sonuc:
        return "hata: " + str(sonuc["hata"])[:120]
    for anahtar in ("satirlar", "ci", "donemler", "kategoriler", "olcumler", "en_eski_acik_kayitlar", "tamlar"):
        if isinstance(sonuc.get(anahtar), list):
            return f"{len(sonuc[anahtar])} satır"
    return f"{len(sonuc)} alan"


def calistir(b: Baglam, ad: str, girdi: object) -> dict[str, Any]:
    """Araci calistirir. Hata modele {"hata": ...} olarak doner (AracHatasi mesaji; beklenmeyen hata sade metin). Cikti boyutu sinirlidir."""
    arac = ARACLAR.get(ad)
    if arac is None:
        return {"hata": f"'{ad[:40]}' adlı araç yok."}
    try:
        sonuc = arac.calistir(b, girdi if isinstance(girdi, dict) else {})
    except AracHatasi as e:
        return {"hata": str(e)}
    except Exception:  # noqa: BLE001 - arac hatasi ajani dusurmesin; ayrinti modele ve kullaniciya gitmez
        return {"hata": "Araç çalıştırılırken beklenmeyen bir hata oluştu."}
    ham = json.dumps(sonuc, ensure_ascii=False, default=str)
    if len(ham) > EN_COK_CIKTI_BAYT:
        return {"hata": "Sonuç çok büyük; adet ve kapsamı daraltarak tekrar çağırın.", "boyut": len(ham)}
    return sonuc

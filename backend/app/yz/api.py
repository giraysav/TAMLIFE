# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""TAM analiz ajani HTTP katmani (/api/v1/yz). Giris yapmis her kullanici kullanir; ajan YALNIZ kullanicinin gorebildigi kartlarla calisir
(araclar gorunurluk suzgecinden gecer; baskasinin karti 404). Analiz arka planda calisir: POST is kimligi doner, GET ilerlemeyi (ajanin arac
cagrilarini) ve sonucu verir.

GET    /durum            hazir mi, model, veri modu, eksik ayarlar (anahtar degeri ASLA donmez)
POST   /analiz           {soru, musteri_id?} -> {id}
GET    /analiz/{id}      canli durum + iz (?ilk=N: N. kayittan sonrasi) + yanit
DELETE /analiz/{id}      iptal
GET    /gecmis           biten analizler;  GET /gecmis/{id}: tek analiz (yanit + iz)
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import musteri_alani
from app.audit import audit_log
from app.db import get_db
from app.deps import require_user
from app.musteri import servis as musteri_servis
from app.ortak import KimlikTipi, ok
from app.session import Principal
from app.yz import isler, saglayici

router = APIRouter(prefix="/api/v1/yz", tags=["yz"])


class AnalizGovde(BaseModel):
    soru: str = Field(min_length=5, max_length=2000)
    musteri_id: int | None = None


def _denetim(user: Principal, islem: str, detay: str = "") -> None:
    audit_log.remember(actor=user.username, action=islem, outcome="allow", module_key="yz", detail=detay)


@router.get("/durum")
def durum(user: Principal = Depends(require_user)) -> dict:
    return ok(saglayici.durum())


@router.post("/analiz")
def analiz_baslat(govde: AnalizGovde, user: Principal = Depends(require_user), db: Session = Depends(get_db)) -> dict:
    if govde.musteri_id is not None:
        musteri_servis.musteri_getir(db, user, govde.musteri_id)  # gorunmeyen kart 404 (varligi sizdirilmaz)
    is_id = isler.baslat(user, govde.soru.strip(), govde.musteri_id, musteri_alani.secili())
    _denetim(user, "yz.analiz_baslat", f"is={is_id} musteri={govde.musteri_id} mod={saglayici.veri_modu()}")
    return ok({"id": is_id})


@router.get("/analiz/{is_id}")
def analiz_oku(is_id: str, ilk: int = Query(0, ge=0, le=10_000), user: Principal = Depends(require_user)) -> dict:
    return ok(isler.oku(is_id[:32], user, ilk))


@router.delete("/analiz/{is_id}")
def analiz_iptal(is_id: str, user: Principal = Depends(require_user)) -> dict:
    iptal_edildi = isler.iptal(is_id[:32], user)
    if iptal_edildi:
        _denetim(user, "yz.analiz_iptal", f"is={is_id[:32]}")
    return ok({"iptal": iptal_edildi})


@router.get("/gecmis")
def gecmis(adet: int = Query(30, ge=1, le=100), user: Principal = Depends(require_user), db: Session = Depends(get_db)) -> dict:
    return ok({"analizler": isler.gecmis(db, user, adet)})


@router.get("/gecmis/{kayit_id}")
def gecmis_kaydi(kayit_id: KimlikTipi, user: Principal = Depends(require_user), db: Session = Depends(get_db)) -> dict:
    return ok(isler.kayit_oku(db, user, kayit_id))

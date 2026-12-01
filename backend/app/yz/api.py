# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""TAM analiz ajani HTTP katmani (/api/v1/yz). Giris yapmis her kullanici kullanir; ajan YALNIZ kullanicinin gorebildigi kartlarla calisir
(araclar gorunurluk suzgecinden gecer; baskasinin karti 404). Analiz arka planda calisir: POST is kimligi doner, GET ilerlemeyi (ajanin arac
cagrilarini) ve sonucu verir.

GET    /durum            model hazir mi, model, veri modu, analiz modu (hizli | ajan), eksik ayarlar (anahtar degeri ASLA donmez)
POST   /analiz           {soru?, musteri_id?, yorum?} -> {id}   (hizli modda soru istege bagli odak notu; model kapaliyken de calisir; yorum: model yorumu istenir mi)
GET    /analiz/{id}      canli durum + iz (?ilk=N: N. kayittan sonrasi) + yanit (hizli modda kural tabanli rapor hemen dolar, model yorumu sonradan eklenir;
                         yorum_durumu: kapali | sirada | bekliyor | hazir | hata | iptal)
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
from app.ortak import KimlikTipi, ok
from app.session import Principal
from app.yz import araclar, isler, saglayici, yerel_sunucu

router = APIRouter(prefix="/api/v1/yz", tags=["yz"])


class AnalizGovde(BaseModel):
    soru: str = Field(default="", max_length=2000)  # hizli modda istege bagli odak notu; ajan modunda en az 5 karakter (isler.baslat denetler)
    musteri_id: KimlikTipi | None = None  # sinir disi deger veritabanina varmadan 422 (db.get'e dev tamsayi gitmez)
    yorum: bool | None = None  # hizli mod: model yorumu istensin mi (verilmezse TAMLIFE_YZ_YORUM varsayilani; yorum kapaliysa her zaman hayir)


def _denetim(user: Principal, islem: str, detay: str = "") -> None:
    audit_log.remember(actor=user.username, action=islem, outcome="allow", module_key="yz", detail=detay)


@router.get("/durum")
def durum(user: Principal = Depends(require_user)) -> dict:
    return ok({**saglayici.durum(), **yerel_sunucu.durum()})  # yonetilen: panel uygulamayi kendisi baslatir/durdurur; calisiyor: su an acik mi


@router.post("/analiz")
def analiz_baslat(govde: AnalizGovde, user: Principal = Depends(require_user), db: Session = Depends(get_db)) -> dict:
    if govde.musteri_id is not None:
        araclar.analiz_cati(db, user, govde.musteri_id)  # gorunmeyen kart 404 (varligi sizdirilmaz); istirak secildiyse catisi da gorunmeli (403)
    is_id = isler.baslat(user, govde.soru.strip(), govde.musteri_id, musteri_alani.secili(), yorum=govde.yorum)
    _denetim(user, "yz.analiz_baslat", f"is={is_id} musteri={govde.musteri_id} mod={saglayici.veri_modu()} analiz={saglayici.ajan_modu()} yorum={govde.yorum}")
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

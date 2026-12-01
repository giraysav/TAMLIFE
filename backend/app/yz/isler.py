# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""Analizler uzun surebilir (ajan: 30-120 sn; hizli modda model yorumu yavas CPU'da dakikalar); bu yuzden istek beklemez: analiz arka plan is parcaciginda
calisir, ilerleme canli okunur. Kullanici basina TEK etkin analiz, panel genelinde EN_COK_ETKIN eszamanli (model yorumunu BEKLEYEN isler haric: bkz. _analiz_asamasinda);
biten is veritabanina yazilir (yz_analiz) ve kayit yazildiktan sonra 'bitti' gorunur; bellekten TTL sonra silinir. Is kaydi yalniz sureci ayakta tutan sunucu belleginde
durur (panel <= 20 kullanici, tek surec).
Iki mod (saglayici.ajan_modu): hizli = kural tabanli rapor 1-3 sn'de hazir (yanit hemen okunur), sonra model yorumu eklenir; ajan = modelin araclari kendisi cagirdigi dongu.
Model yorumlari TEK SIRADA calisir (tek yuvali yerel sunucu; ikinci istek ilkinin suresini yer): bekleyen is 'sirada' gorunur.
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
from app.dil import ayarla as dil_ayarla
from app.dil import geri_al as dil_geri_al
from app.dil import m
from app.dil import secili as dil_secili
from app.models import Customer, YzAnaliz
from app.ortak import UygulamaHatasi, simdi
from app.session import Principal
from app.yz import ajan, araclar, hizli, saglayici, yerel_sunucu

KAYIT = logging.getLogger("tamlife.yz")
YORUM_BASLIGI = "## YZ yorumu (yerel model; bulgularla birlikte okuyun)"  # kucuk model: akici ama hatali olabilir; kullaniciya acikca soylenir
EN_COK_ETKIN = 4
TTL_SN = 3600
YORUM_SIRASI = threading.Semaphore(1)  # tek yuvali yerel model: ayni anda tek yorum
EN_COK_SIRA = 3  # yorum icin bekleyebilecek is sayisi (calisan yorum haric); dolunca yeni yorum istegi "sira dolu" hatasi alir, rapor yine okunur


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
    # hizli mod: kural tabanli rapor hemen yanit'a yazilir; model yorumu (istenmisse) sonradan eklenir
    yorum_iste: bool = False
    yorum_durumu: str = ""  # "" (ajan modu) | kapali (ayar yok / yonetici kapatti) | istenmedi (kullanici istemedi; sonradan istenebilir) | sirada | bekliyor | hazir | hata | iptal
    yorum_hata: str = ""
    yorum_baslangic: float | None = None
    yorum_bitis: float | None = None
    yorum_uyari: str = ""
    yorum_metni: str = ""  # yalniz model yorumu (uyari dahil): Kayit Takibi RCA karti raporsuz, yalniz yorumu gosterir
    tur: str = "analiz"  # analiz | rca (Kayit Takibi > Cozum tavsiyeleri > YZ yorumu: ayni kuyruk / iptal / gecmis altyapisi)
    yil: int | None = None  # rca: kok neden yili
    dil: str = "tr"  # istegin dili: arka plan is parcacigi bos baglamla baslar (ContextVar kopyalanmaz), hata mesajlari bu dilde uretilsin


_ISLER: dict[str, Is] = {}
_KILIT = threading.Lock()


def _yorum_asamasinda(i: Is) -> bool:
    return i.durum == "calisiyor" and i.yorum_durumu in ("sirada", "bekliyor")


def _analiz_asamasinda(i: Is) -> bool:
    """Kural tabanli analiz (1-3 sn) ya da ajan dongusu suruyor. Model yorumunu BEKLEYEN isler sayilmaz: yorum 3-11 dk surebilir; sayilsaydi EN_COK_ETKIN (4) is
    yorum beklerken HERKESIN anlik kural tabanli analizi de 429 ile kilitlenirdi, kullanici da yorum beklerken baska analiz baslatamazdi (gercek olcumde yakalandi).
    Yorum asamasi ayri sinirlanir: EN_COK_SIRA bekleyen, kullanici basina 1 yorum (bkz. _yorum)."""
    return i.durum == "calisiyor" and i.yorum_durumu not in ("sirada", "bekliyor")


def _temizle() -> None:
    sinir = time.monotonic() - TTL_SN
    for k in [k for k, i in _ISLER.items() if i.bitis is not None and i.bitis < sinir]:
        del _ISLER[k]


def sifirla() -> None:
    """Testler: bellekteki isleri atar ve yorum yuvasini yenisiyle degistirir (onceki testten kalan, serbest birakilmamis yuva sonrakini bloklamasin).
    Eski yuvayi tutan _yorum / _isci_bitince_birak kendi yuva nesnesini kullanir: yeni yuvayi fazla birakmaz."""
    global YORUM_SIRASI
    with _KILIT:
        _ISLER.clear()
        YORUM_SIRASI = threading.Semaphore(1)


def baslat(user: Principal, soru: str, musteri_id: int | None, alan: str, *, yorum: bool | None = None, hedef: Any = None, tur: str = "analiz", yil: int | None = None) -> str:
    """Yeni analiz isi acar; is kimligi doner. Ajan modunda model hazir degilse 503 ve soru gerekir; hizli modda model olmadan da calisir (yalniz yorum atlanir).
    yorum: hizli modda model yorumu istendi mi (None: TAMLIFE_YZ_YORUM varsayilani; bkz. saglayici.yorum_istenir_mi).
    Kullanicinin etkin isi varsa 409; panel doluysa 429. hedef: testler (is govdesi)."""
    if tur == "analiz" and saglayici.ajan_modu() == "ajan":
        saglayici.hazir_olmali()
        if len(soru) < 5:
            raise UygulamaHatasi(422, m("Soru en az 5 karakter olmalı.", "The question must be at least 5 characters."))
    with _KILIT:
        _temizle()
        etkin = [i for i in _ISLER.values() if _analiz_asamasinda(i)]  # model yorumunu BEKLEYEN isler sayilmaz (bkz. _analiz_asamasinda)
        if any(i.kullanici == user.username for i in etkin):
            raise UygulamaHatasi(409, m("Devam eden bir analiziniz var; bitmesini bekleyin ya da iptal edin.", "You already have an analysis running; wait for it or cancel it."))
        if len(etkin) >= EN_COK_ETKIN:
            raise UygulamaHatasi(429, m("Şu an çok sayıda analiz çalışıyor; birkaç dakika sonra deneyin.", "Too many analyses are running; try again in a few minutes."))
        i = Is(id=uuid.uuid4().hex[:12], kullanici=user.username, customer_id=musteri_id, soru=soru, yorum_iste=saglayici.yorum_istenir_mi(yorum) if tur == "analiz" else True, dil=dil_secili(), tur=tur, yil=yil)
        _ISLER[i.id] = i
    threading.Thread(target=hedef or _kos, args=(i, user, alan), name=f"yz-{i.id}", daemon=True).start()
    return i.id


def _etiket(db: Session, i: Is) -> str:
    """Hizli modda odak notu istege bagli: bos soru ile kaydedilen analiz gecmiste ayirt edilemezdi. Etiket 'Alfa Holding analizi' / 'Portföy analizi'."""
    if i.tur == "rca":
        return m(f"Kayıt Takibi RCA yorumu ({i.yil})", f"Record Tracking RCA commentary ({i.yil})")
    if i.customer_id is None:
        return m("Portföy analizi", "Portfolio analysis")
    ad = db.scalar(select(Customer.name).where(Customer.id == i.customer_id))
    return f"{ad} " + m("analizi", "analysis") if ad else m("Müşteri analizi", "Customer analysis")


def _kaydet(i: Is, mod: str) -> None:
    with oturum() as db:
        satir = YzAnaliz(
            username=i.kullanici, customer_id=i.customer_id, question=i.soru or _etiket(db, i), answer=i.yanit or i.hata, status=i.durum, trace=i.iz,
            usage=i.kullanim, model=i.model, mode=mod, duration_s=i.sure_sn, created_at=simdi(),
        )  # fmt: skip
        db.add(satir)
        db.commit()
        i.kayit_id = satir.id


def _ajan(i: Is, user: Principal) -> str:
    """Ajan modu: modelin araclari kendisi cagirdigi dongu (hizli donanim). Donus: veri modu."""
    yerel_sunucu.hazirla(iptal=i.iptal.is_set)  # panel yonetiyorsa uygulamayi baslatir (model yuklenir)
    if i.iptal.is_set():
        raise ajan.Iptal
    with oturum() as db:
        r = ajan.calistir(db, user, i.soru, i.customer_id, ilerleme=i.iz.append, iptal=i.iptal.is_set)
    i.yanit, i.kullanim, i.model, i.sure_sn = r["yanit"], {**r["kullanim"], "durdu": r["durdu"]}, r["model"], r["sure_sn"]
    i.durum = "tamam" if i.yanit else "hata"
    i.hata = "" if i.yanit else m("YZ boş yanıt döndürdü.", "The AI returned an empty answer.")
    return r["mod"]


def _hizli(i: Is, user: Principal, mod: str) -> str:
    """Hizli mod: kural tabanli rapor ANINDA yanit'a yazilir (kullanici okumaya baslar); model ayarliysa kisa yorum arkadan eklenir."""
    with oturum() as db:
        r = hizli.analiz(db, user, i.customer_id, mod=mod)
    i.iz.extend(r.adimlar)
    i.yanit = r.metin
    i.kullanim = {"mod": "hizli", "arac": len(r.adimlar), "tur": 0, "girdi_token": 0, "cikti_token": 0, "bulgu": r.bulgu_sayisi}
    d = saglayici.durum()
    if not d["hazir"] or saglayici.yorum_modu() == "kapali" or r.sonuc.yapilamadi:
        i.yorum_durumu = "kapali"  # model yok / yonetici kapatti / analiz yapilamadi (yorumlanacak bulgu yok: modele bosuna dakikalar harcatma)
    elif not i.yorum_iste:
        i.yorum_durumu = "istenmedi"  # model hic cagrilmaz (CPU bosta kalir); kullanici raporu okuyup isterse yorum sonradan istenir
    else:
        i.model = d["model"] or ""
        _yorum(i, r)
    i.durum = "tamam"
    return mod


def _rca(i: Is, user: Principal, mod: str) -> str:
    """Kayit Takibi > Cozum tavsiyeleri > YZ yorumu: kok neden gruplari (yalniz kok neden metni ve sayilar) yerel modele verilir, yorum arka planda gelir. Yerlesik
    oneriler sayfada zaten vardir; bu is yalniz model yorumudur (rapor yok). Kuyruk, iptal, onbellek ve kullanici basina tek yorum siniri YZ Analizi ile ortaktir."""
    from app.onedesk import servis as onedesk_servis  # dairesel ice aktarmayi onler

    with oturum() as db:
        ozet = onedesk_servis.rca_ozeti(db, user, i.yil)
        takma = araclar.takma_olustur(db, mod)
    i.yil = ozet["yil"]
    gruplar = ozet["ortak_noktalar"]
    i.kullanim = {"mod": "rca", "arac": 0, "tur": 0, "girdi_token": 0, "cikti_token": 0, "grup": len(gruplar)}
    d = saglayici.durum()
    if not gruplar:
        i.yorum_durumu = "kapali"
        i.hata = m("Bu yıl için kök nedeni girilmiş kapanan kayıt yok.", "There are no closed records with a root cause for this year.")
    elif not d["hazir"] or saglayici.yorum_modu() == "kapali":
        i.yorum_durumu = "kapali"
        i.hata = m("YZ yorumu şu an kapalı.", "The AI commentary is currently off.")
    else:
        i.model = d["model"] or ""
        _yorum(i, hizli.rca_raporu(gruplar, takma))
    i.durum = "tamam"
    return mod


def _yorum(i: Is, r: hizli.Rapor) -> None:
    """Model yorumu: tek sirada, iptal edilebilir. Hata analizi dusurmez: rapor kalir, yorum_durumu 'hata' olur.
    Sinirlar (atomik, kilit altinda): kullanici basina TEK bekleyen / suren yorum; en cok EN_COK_SIRA bekleyen. Asilirsa yorum_durumu 'hata' (rapor kalir)."""
    with _KILIT:
        digerleri = [j for j in _ISLER.values() if j is not i and _yorum_asamasinda(j)]
        if any(j.kullanici == i.kullanici for j in digerleri):
            i.yorum_durumu = "hata"
            i.yorum_hata = m("Bir önceki YZ yorumunuz hâlâ sürüyor; bitmesini (ya da iptalini) bekleyip yeniden isteyin.", "Your previous AI commentary is still running; wait for it (or cancel it) and request again.")
            return
        if sum(1 for j in digerleri if j.yorum_durumu == "sirada") >= EN_COK_SIRA:
            i.yorum_durumu = "hata"
            i.yorum_hata = m("YZ yorum sırası dolu; birkaç dakika sonra yeniden isteyin.", "The AI commentary queue is full; request again in a few minutes.")
            return
        i.yorum_durumu = "sirada"
    sira = YORUM_SIRASI  # bu yorumun yuvasi: sifirla() modul degiskenini degistirse de ayni nesne alinir ve birakilir
    while not sira.acquire(timeout=1.0):
        if i.iptal.is_set():
            i.yorum_durumu = "iptal"
            return
    devir = False  # True: sira yuvasini iptal edilen yorumun arka plan istegi bitince _isci_bitince_birak birakir
    try:
        if i.iptal.is_set():  # analiz / sira beklenirken iptal: model uygulamasi hic baslatilmaz
            i.yorum_durumu = "iptal"
            return
        i.yorum_durumu, i.yorum_baslangic = "bekliyor", time.monotonic()
        kutu: dict[str, Any] = {}

        def calis() -> None:
            dil_ayarla(i.dil)  # yeni is parcacigi: dil baglami yok; hata mesajlari istegin dilinde
            try:
                kutu["yorum"] = hizli.yorum(r, i.soru, iptal=i.iptal.is_set)  # uygulamayi saglayici.mesaj baslatir (onbellek isabetinde baslatilmaz); iptalde istek gitmez
            except UygulamaHatasi as e:
                kutu["hata"] = e.mesaj
            except Exception:  # noqa: BLE001 - yardimci is parcacigi sessiz olmez: kayit + sade mesaj
                KAYIT.exception("yz yorumu beklenmeyen hata (is=%s)", i.id)
                kutu["hata"] = m("Yorum üretilirken beklenmeyen bir hata oluştu.", "An unexpected error occurred while generating the commentary.")

        t = threading.Thread(target=calis, name=f"yz-yorum-{i.id}", daemon=True)
        t.start()
        while t.is_alive():
            t.join(1.0)
            if i.iptal.is_set():
                kapandi = yerel_sunucu.durdur(en_cok_kullanan=1)  # panelin baslattigi uygulamayi kapatir: hesaplama gercekten durur (baskasinin uygulamasina dokunulmaz)
                i.yorum_durumu = "iptal"
                if not kapandi and t.is_alive():  # uygulama kapatilamadi (panelin degil / baska istekler de kullaniyor): istek arkada surer, yuva onun bitisine dek dolu kalir
                    devir = True
                    threading.Thread(target=_isci_bitince_birak, args=(t, sira), name=f"yz-yuva-{i.id}", daemon=True).start()
                return
        if "yorum" not in kutu:
            i.yorum_durumu, i.yorum_hata = "hata", kutu.get("hata", "")
        elif not kutu["yorum"]["yorum"]:
            i.yorum_durumu, i.yorum_hata = "hata", m("YZ boş yorum döndürdü.", "The AI returned an empty commentary.")
        else:
            y = kutu["yorum"]
            i.yanit = (
                r.metin + "\n\n" + YORUM_BASLIGI + "\n" + y["yorum"] + (f"\n\n**Dikkat:** bu yorumdaki şu sayılar bulgularda geçmiyor, doğrulayın: {y['uyari']}." if y["uyari"] else "")
                if r.metin else y["yorum"]  # rapor yoksa (RCA yorumu) yalniz yorum
            )
            i.yorum_uyari = y["uyari"]
            i.yorum_metni = y["yorum"] + (m(f" Dikkat: şu sayılar gruplarda geçmiyor, doğrulayın: {y['uyari']}.", f" Note: these numbers are not in the groups, please verify: {y['uyari']}.") if y["uyari"] else "")
            i.model = y["model"] or i.model
            i.kullanim = {**i.kullanim, "tur": 1, **y["kullanim"], "onbellek": y["onbellek"]}
            i.yorum_durumu = "hazir"
    finally:
        i.yorum_bitis = time.monotonic()
        if not devir:
            sira.release()


def _isci_bitince_birak(isci: threading.Thread, sira: threading.Semaphore) -> None:
    """Iptal edilen yorumun model istegi hala suruyorsa (uygulama kapatilamadi) sira yuvasi ancak istek bitince bosalir; yoksa siradaki yorum ayni modele ikinci istek acardi."""
    isci.join()
    sira.release()


def _kos(i: Is, user: Principal, alan: str) -> None:
    """Is parcacigi govdesi: kendi veritabani oturumu ve musteri alani baglami (istek baglami bu parcaciga tasinmaz)."""
    jeton = musteri_alani.ayarla(alan)
    dil_jetonu = dil_ayarla(i.dil)
    mod = saglayici.veri_modu()
    try:
        mod = _rca(i, user, mod) if i.tur == "rca" else _ajan(i, user) if saglayici.ajan_modu() == "ajan" else _hizli(i, user, mod)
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
        try:
            _kaydet(i, mod)
        except Exception:  # noqa: BLE001 - gecmis yazilamasa da kullanici sonucu gorur
            KAYIT.exception("yz analizi kaydedilemedi (is=%s)", i.id)
        finally:
            dil_geri_al(dil_jetonu)
            i.bitis = time.monotonic()  # SON adim: oku() isi ancak kayit (kayit_id) yazildiktan sonra 'bitti' gosterir (eskiden durum 'tamam' olup kayit_id birkac ms bos kalirdi)


def _gorunur(i: Is, user: Principal) -> bool:
    return i.kullanici == user.username or user.is_admin


def oku(is_id: str, user: Principal, ilk: int = 0) -> dict[str, Any]:
    """Is durumu. ilk: bu siradan sonraki iz kayitlari (canli ilerleme; arayuz sayfalar). Baskasinin isi 404."""
    with _KILIT:
        i = _ISLER.get(is_id)
        if i is None or not _gorunur(i, user):
            raise UygulamaHatasi(404, m("Analiz bulunamadı.", "Analysis not found."))
        iz = list(i.iz)
        simdi = time.monotonic()
        return {
            "id": i.id, "durum": i.durum if i.bitis is not None else "calisiyor", "iz": iz[max(0, ilk):], "iz_sayisi": len(iz), "yanit": i.yanit, "hata": i.hata, "kullanim": i.kullanim,
            "model": i.model, "gecen_sn": round((i.bitis or simdi) - i.baslangic, 1), "kayit_id": i.kayit_id,
            "yorum_durumu": i.yorum_durumu, "yorum_hata": i.yorum_hata, "yorum_uyari": i.yorum_uyari, "yorum": i.yorum_metni, "tur": i.tur,
            "yorum_gecen_sn": round((i.yorum_bitis or simdi) - i.yorum_baslangic, 1) if i.yorum_baslangic is not None else 0.0, "yorum_tahmin_sn": hizli.tahmin_sn(),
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

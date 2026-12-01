# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""KURAL TABANLI DERIN ANALIZ (bulgu motoru). 2026-11-29: bu sunucuda YZ modeli cok yavas (AVX yok, ~1-5 token/sn), arac cagiran ajan dongusu
mumkun degil. Bu yuzden analizin AGIR ISI model degil, kod yapar: ajanin kullandigi salt okunur araclari (araclar.py) sabit bir planla KENDISI cagirir,
sonuclari esiklerle yorumlar ve kanitli bulgu uretir (trend ivmesi, tek CI'da yogunlasma, mesai disi yogunluk, bekleyen / unutulmus kayit, kapanma
suresi uzamasi, devre kalitesi, erken uyari, rapor eksigi, portfoye gore sapma, ekip yuku). Sonuc ANINDA hazir ve model kapaliyken de calisir;
yerel YZ modeli (varsa) yalniz kisa bir yonetici yorumu ekler (isler.py). Hizli donanimda ajan modu (TAMLIFE_YZ_AJAN_MODU=ajan) ayni araclarla modelin kendisinin
sormasini saglar. Esikler asagida sabit ve gerekcelidir; kalibre edilmemistir, bulgu metni sayiyi ve kaynak araci gosterir.

2026-12-01 gercek veri taramasi (193 musteri, canli veritabani, salt okunur) sonrasi duzeltmeler: aylik rapor kurali ay basinda herkese yanlis alarm veriyordu (153/193);
"uzun suredir acik kayit" 103 musteride YUKSEK cikiyordu (alarmlar yuzlerce gun kapanmiyor: alarm ayri, daha dusuk esikle); bos aylar 0 ile doldurulmadan "onceki
donemlerin ortalamasi" sisiyor ve bayat (son tam ay olmayan) trend bulgusu cikiyordu; devre kurali yalniz ilk 4 olcume bakiyordu; arac hatasi "her sey normal" diye
maskeleniyordu; tek ornekli aylarda x439 gibi anlamsiz oranlar cikiyordu.
"""

from __future__ import annotations

import json
import re
import statistics
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.models import Customer
from app.yz import araclar

_UZUN_CI = re.compile(r"nw_li_[A-Za-z0-9_.\-]{20,}")
SEVIYE_SIRASI = {"yuksek": 0, "orta": 1, "dusuk": 2}
SEVIYE_ADI = {"yuksek": "Yüksek", "orta": "Orta", "dusuk": "Düşük"}
KAYNAK_ADI = {  # raporda arac anahtari degil okunur ad gorunur (arayuzdeki adim adlariyla ayni)
    "portfoy_ozeti": "Portföy özeti", "musteri_listesi": "Müşteri listesi", "musteri_detayi": "Müşteri detayı", "kayit_trendi": "Kayıt trendi", "ci_kirilimi": "CI kırılımı",
    "kategori_dagilimi": "Kategori dağılımı", "acik_kayitlar": "Açık kayıtlar", "erken_uyari_listesi": "Erken uyarı listesi", "ekip_yuku": "Ekip yükü", "devre_performansi": "Devre performansı",
}  # fmt: skip
KAYIT_ADI = {"alarm": "alarm", "sikayet": "şikayet", "talep": "talep"}

# Esikler (kalibre edilmemis; gerekce yanlarinda)
TREND_AY = 6  # trend penceresi: icinde bulunulan ay haric son 6 TAKVIM ayi (kaydi olmayan aylar 0 sayilir)
ARTIS_ORAN = 1.5  # son tam ay, onceki 4 ayin ortalamasinin 1,5 kati: belirgin ivme
ARTIS_YUKSEK = 2.0
ARTIS_EN_AZ = {"alarm": 20, "sikayet": 4, "talep": 6}  # kucuk sayilarda oran yaniltir: bu adedin altinda ivme aranmaz
KAPANMA_ORAN = 1.5
KAPANMA_EN_AZ_SAAT = 24.0
KAPANMA_EN_AZ_ORNEK = 3  # son ayda en az 3 kayit: tek kayitlik ayin kapanma suresi oran icin yetersiz (gercek veride x439 cikti)
KAPANMA_TABAN_SAAT = 1.0  # onceki ortalama bunun altindaysa oran anlamsiz
CI_PAY = 0.40  # tek CI payi: tekrarlayan ariza gostergesi
CI_PAY_YUKSEK = 0.60
CI_EN_AZ = 10
CI_FARKLI_EN_AZ = 3  # 'yogunlasma' bir karsilastirma ister: 1-2 CI'li musteride tek CI'nin payi zaten >= %50'dir (kendi tek devresinin alarmlari), bulgu bos olurdu
KATEGORI_PAY = 0.40
MESAI_DISI = {"alarm": 0.65, "sikayet": 0.40, "talep": 0.40}  # alarmlar dogasi geregi gece de gelir: portfoy ortalamasi ~%65 (alarm), ~%29 (sikayet)
MESAI_DISI_EN_AZ = 15
# Acik kayit yasi (gun -> seviye, buyukten kucuge). Esikler 2026-12-01'de GERCEK yas dagilimina bakilarak secildi (musteri ailesi basina en eski acik kayit):
#   sikayet: ortanca 3,7 gun, p90 62 -> 7 / 14 gun anlamli (yalniz ~%18 aile >= 14 gun); yuksek yalniz burada (insan kapatir, acil).
#   talep  : ortanca 32 gun, %33'u >= 180 gun (talepler haftalar surer, eskiler yaygin) -> 14 gun dusuk, 60 gun orta; asla yuksek (14 gunde 43 musteri yuksek cikiyordu).
#   alarm  : ortanca 129 gun, %66'si >= 90 gun (alarmlar neredeyse hic kapanmaz): yas AYIRT EDICI DEGIL, birikimin BUYUKLUGU anlamli -> ALARM_BIRIKIM (sayi + yas).
ACIK_ESIK = {"sikayet": ((14.0, "yuksek"), (7.0, "orta")), "talep": ((60.0, "orta"), (14.0, "dusuk"))}
ALARM_BIRIKIM = ((100, 30.0, "orta"), (10, 30.0, "dusuk"))  # (en az acik alarm sayisi, en eski alarm yasi gun, seviye): 581 acik alarmi olan ile 1 alarmi olan ayni degil
ACIK_ALARM_EN_AZ = 10  # portfoy sirasi bulgusu icin en az bu kadar acik alarm (hepsi 0 iken "2. sirada" demek anlamsiz)
PORTFOY_EN_AZ = 20  # 'ilk 5' siralamalari ve 'ilk 5'te toplanma' ancak bu kadar musterilik portfoyde anlamli (3 musterilik portfoyde herkes ilk 5'te, ilk 5 payi hep %100)
DEVRE_BULGU_EN_COK = 3  # musteri basina en cok bu kadar devre bulgusu gosterilir (kalani 'eksik veri'de sayilir)
UYARI_ADI = {"kritik": "kritik", "yuksek": "yüksek", "izle": "izleme", "normal": "normal"}  # erken uyari seviyesi: ham kod degil okunur ad
ERISIM_ORTA = 0.999
ERISIM_YUKSEK = 0.995
KAYIP_ORTA = 0.01  # erken uyari ile ayni: paket kaybi %1 ustu (musteri/erken_uyari.py KAYIP_ESIGI)
DEVRE_EN_AZ_SAAT = 24  # olcum saati bundan azsa (ayin ilk gunleri) o donem degerlendirilmez
RAPOR_SON_GUN = 12  # onceki ayin raporu AYIN ILK GUNLERINDE hazirlanir (2026-10 donemi 2-13 Kasim'da olustu): bu gunden once yalniz 2 ay oncesi beklenir
YUK_ES = 1.2  # kapasite modeli dolulugu bunun uzerindeyse asiri yuklu (demo parametreleri; yon gosterir)


@dataclass
class Bulgu:
    seviye: str
    baslik: str
    kanit: str
    kaynak: str
    risk: str
    eylem: str
    izleme: str = ""


@dataclass
class Sonuc:
    kod: str
    bulgular: list[Bulgu] = field(default_factory=list)
    eksik: list[str] = field(default_factory=list)
    ozet_satiri: str = ""
    adimlar: list[dict[str, Any]] = field(default_factory=list)  # iz: hangi arac cagrildi, ne dondu
    yapilamadi: bool = False  # ana veri alinamadi: rapor "bulgu yok / normal" DEMEZ
    veri_eksik: bool = False  # bazi araclar hata verdi: "bulgu yok" olsa bile "izleme duzenini surdurun" denmez, analizin yeniden calistirilmasi onerilir


def _s(v: float, ondalik: int = 1) -> str:
    return f"{v:.{ondalik}f}".replace(".", ",").rstrip("0").rstrip(",") if ondalik else f"{v:.0f}"


def _dagilim(bulgular: list[Bulgu]) -> str:
    """'5 bulgu (1 yüksek, 1 orta, 3 düşük öncelik)'; bulgu yoksa 'bulgu yok'."""
    if not bulgular:
        return "bulgu yok"
    parca = [f"{n} {SEVIYE_ADI[k].lower()}" for k in SEVIYE_SIRASI if (n := sum(1 for x in bulgular if x.seviye == k))]
    return f"{len(bulgular)} bulgu ({', '.join(parca)} öncelik)"


def _aylik_seri(donemler: list[dict], bugun: date, adet: int = TREND_AY) -> list[dict]:
    """Icinde bulunulan ay HARIC son `adet` takvim ayi icin SUREKLI seri (eskiden yeniye). kayit_trendi araci yalniz kaydi olan aylari doner; bosluklari 0 ile doldurmazsak
    'onceki donemlerin ortalamasi' sisiyor ve son listelenen ay bayat (bir onceki takvim ayi degil) olabiliyor (gercek veride 11 bayat bulgu). Kismi (guncel) ay trendi yaniltir: haric."""
    var = {d["donem"]: d for d in donemler}
    y, a = bugun.year, bugun.month
    anahtarlar = []
    for _ in range(adet):
        a -= 1
        if a == 0:
            y, a = y - 1, 12
        anahtarlar.append(f"{y}-{a:02d}")
    anahtarlar.reverse()
    return [var.get(k) or {"donem": k, "acilan": 0, "kapanan": 0, "mesai_disi_oran": None, "ort_kapanma_saat": None} for k in anahtarlar]


def _beklenen_rapor_donemi(bugun: date) -> str:
    """Raporu simdiye dek gonderilmis olmasi gereken en yeni donem: ayin ilk RAPOR_SON_GUN gunu icinde 2 ay oncesi, sonra 1 ay oncesi."""
    y, a = bugun.year, bugun.month - (1 if bugun.day > RAPOR_SON_GUN else 2)
    while a <= 0:
        y, a = y - 1, a + 12
    return f"{y}-{a:02d}"


# --- tek musteri kurallari (saf: arac ciktilarini alir) ----------------------------------------------------------------------------
def trend_kurali(tur: str, donemler: list[dict], bugun: date) -> list[Bulgu]:
    seri = _aylik_seri(donemler, bugun)
    son, onceki = seri[-1], seri[-5:-1]  # son = bir onceki takvim ayi; onceki = ondan onceki 4 ay
    ad = KAYIT_ADI[tur]
    sonuc: list[Bulgu] = []
    ort = statistics.fmean(d["acilan"] for d in onceki)
    if son["acilan"] >= ARTIS_EN_AZ[tur] and (ort == 0 or son["acilan"] >= ARTIS_ORAN * ort):
        oran = son["acilan"] / ort if ort else None
        kanit = f"{son['donem']} döneminde {son['acilan']} {ad}; " + (f"önceki {len(onceki)} dönemin ortalaması {_s(ort)} (×{_s(oran)})." if oran else f"önceki {len(onceki)} dönemde hiç kayıt yoktu.")
        sonuc.append(Bulgu(
            "yuksek" if (oran or 0) >= ARTIS_YUKSEK else "orta", f"{ad.capitalize()} sayısında artış", kanit, "kayit_trendi",
            f"Artan {ad} hacmi hizmet kalitesinde bozulma ya da yeni bir arıza kaynağına işaret eder; SLA ve müşteri memnuniyeti riski.",
            "Artışın hangi CI / kategoriden geldiğini ayrıştırın; ortak bir neden varsa kalıcı çözüm talebi açın.",
            f"Bir sonraki dönemde {ad} sayısının {_s(ort)} düzeyine inmesi." if ort else f"Bir sonraki dönemde {ad} sayısının belirgin azalması.",
        ))  # fmt: skip
    kapanma = [d for d in seri if d.get("ort_kapanma_saat") is not None]
    if len(kapanma) >= 3 and kapanma[-1] is son and son["acilan"] >= KAPANMA_EN_AZ_ORNEK:  # son ayin verisi olmali (bayat degil) ve yeterli ornek
        son_k, onc_k = son["ort_kapanma_saat"], statistics.fmean(d["ort_kapanma_saat"] for d in kapanma[:-1][-4:])
        if son_k >= KAPANMA_EN_AZ_SAAT and onc_k >= KAPANMA_TABAN_SAAT and son_k >= KAPANMA_ORAN * onc_k:
            sonuc.append(Bulgu(
                "orta", f"{ad.capitalize()} kapanma süresi uzuyor",
                f"{son['donem']} döneminde ortalama kapanma {_s(son_k)} saat; önceki dönemlerde {_s(onc_k)} saat (×{_s(son_k / onc_k)}).", "kayit_trendi",
                "Uzayan çözüm süresi müşteri tarafında bekleme ve eskalasyon riskini artırır.",
                "Geciken kayıtların ortak noktasını (ekip, kategori, bağımlılık) inceleyin; çözüm sürecinde tıkanan adımı belirleyin.",
                f"Ortalama kapanma süresinin {_s(onc_k)} saate yaklaşması.",
            ))  # fmt: skip
    son3 = seri[-3:]
    acilan, kapanan = sum(d["acilan"] for d in son3), sum(d["kapanan"] for d in son3)
    if acilan >= 10 and acilan - kapanan >= max(5, 0.3 * acilan):
        sonuc.append(Bulgu(
            "orta", f"{ad.capitalize()} birikimi",
            f"Son 3 tam dönemde {acilan} {ad} açıldı, {kapanan} kapandı (fark {acilan - kapanan}).", "kayit_trendi",
            "Kapanmayan kayıtlar birikir; eskiyen kayıt müşteri güvenini ve SLA'yı zedeler.", "Açık kayıtları yaşa göre gözden geçirip kapatılabilecekleri kapatın, bekleyenler için müşteriyi bilgilendirin.",
            "Açık kayıt sayısının azalması.",
        ))  # fmt: skip
    top = sum(d["acilan"] for d in seri)
    oranlar = [(d["acilan"], d["mesai_disi_oran"]) for d in seri if d.get("mesai_disi_oran") is not None]
    if top >= MESAI_DISI_EN_AZ and oranlar:
        agirlikli = sum(n * o for n, o in oranlar) / max(1, sum(n for n, _ in oranlar))
        if agirlikli >= MESAI_DISI[tur]:
            sonuc.append(Bulgu(
                "dusuk", f"{ad.capitalize()} kayıtlarının çoğu mesai dışı",
                f"Son {len(oranlar)} dönemde {ad} kayıtlarının %{_s(agirlikli * 100, 0)} kadarı mesai dışında açılmış.", "kayit_trendi",
                "Mesai dışı yoğunluk 7/24 erişilebilirlik ve eskalasyon yükünü artırır.", "Mesai dışı kayıtların hangi CI / saat aralığında toplandığına bakın; planlı çalışma ya da otomasyon fırsatı arayın.",
                "Mesai dışı oranın düşmesi.",
            ))  # fmt: skip
    return sonuc


def ci_kurali(ci: dict, tur: str = "alarm") -> list[Bulgu]:
    """Tek CI'da yogunlasma. Konumu bos kayitlar ('—') CI sayilmaz; CI_FARKLI_EN_AZ'dan az CI'li musteride yogunlasma aranmaz (bkz. sabitin aciklamasi)."""
    satirlar = [s for s in (ci.get("ci") or []) if s.get("ci") != "—"]
    toplam = ci.get("toplam_kayit", 0)
    farkli = ci.get("farkli_ci", len(satirlar))
    if not satirlar or toplam < CI_EN_AZ or farkli < CI_FARKLI_EN_AZ:
        return []
    ilk = satirlar[0]
    sonuc = []
    if ilk["adet"] >= CI_EN_AZ and ilk["pay"] >= CI_PAY:
        sure = f"; ortalama kapanma {_s(ilk['ort_kapanma_saat'])} saat" if ilk.get("ort_kapanma_saat") is not None else ""
        sonuc.append(Bulgu(
            "yuksek" if ilk["pay"] >= CI_PAY_YUKSEK else "orta", "Tek CI'da yoğunlaşma (tekrarlayan arıza)",
            f"{KAYIT_ADI[tur].capitalize()} kayıtlarının %{_s(ilk['pay'] * 100, 0)} kadarı tek CI'dan geliyor ({ilk['ci']}; {ilk['adet']}/{toplam} kayıt, {farkli} farklı CI içinde){sure}.",
            "ci_kirilimi", "Aynı CI'daki tekrar eden arızalar kalıcı çözülmemiş bir sorunu ve SLA ihlali riskini gösterir.",
            f"{ilk['ci']} için kök neden incelemesi ve kalıcı çözüm talebi açın (hat/cihaz yedekliliği, saha müdahalesi).", f"{ilk['ci']} kayıt sayısının düşmesi.",
        ))  # fmt: skip
    elif len(satirlar) >= 3 and sum(s["pay"] for s in satirlar[:3]) >= 0.8 and farkli >= 5:
        sonuc.append(Bulgu(
            "orta", "Kayıtlar birkaç CI'da toplanıyor", f"İlk 3 CI toplam kaydın %{_s(sum(s['pay'] for s in satirlar[:3]) * 100, 0)} kadarını üretiyor ({', '.join(s['ci'] for s in satirlar[:3])}).", "ci_kirilimi",
            "Yoğunlaşma, az sayıda hat/cihazın sorunlu olduğunu düşündürür.", "Bu üç CI için ortak neden (bölge, ekipman, servis sağlayıcı) araştırın.", "İlk 3 CI payının düşmesi.",
        ))  # fmt: skip
    return sonuc


def kategori_kurali(kat: dict, tur: str) -> list[Bulgu]:
    k = (kat.get("kategoriler") or [])[:1]
    if len(kat.get("kategoriler") or []) < 2:
        return []  # tek kategori (ornegin alarmlarin hepsi "AVAILABILITY") baskinlik degil, bilgi tasimaz
    if k and kat.get("toplam_kayit", 0) >= CI_EN_AZ and k[0]["pay"] >= KATEGORI_PAY:
        return [Bulgu(
            "dusuk", f"Baskın {KAYIT_ADI[tur]} kategorisi", f"{KAYIT_ADI[tur].capitalize()} kayıtlarının %{_s(k[0]['pay'] * 100, 0)} kadarı \"{k[0]['kategori']}\" kategorisinde ({k[0]['adet']}/{kat['toplam_kayit']}).",
            "kategori_dagilimi", "Tek sorun türünün baskınlığı sistematik bir nedene işaret edebilir.", f"\"{k[0]['kategori']}\" kayıtlarının ortak nedenini inceleyin.", "Baskın kategori payının düşmesi.",
        )]  # fmt: skip
    return []


def acik_kurali(acik: dict[str, dict]) -> list[Bulgu]:
    """Tur basina (sikayet / talep / alarm) en eski acik kayitlar -> yas bulgusu. acik_kayitlar araci yalniz EN ESKI birkac kaydi doner (adet siniri) ve ailenin
    (cati + istirakler) toplam acik sayisini `toplam_acik`ta verir: musteri_detayi'ndaki sayaclar yalniz catinin kendi kayitlaridir, yas ile ayni kapsamda degildir.
    Esikler gercek yas dagilimina gore secildi (bkz. ACIK_ESIK / ALARM_BIRIKIM aciklamasi): sikayet yas esigiyle, talep daha
    genis yas esigiyle (asla yuksek), alarm YAS ile degil BIRIKIMIN BUYUKLUGU ile (alarmlar neredeyse hic kapanmaz: yas ayirt edici degil)."""
    sonuc: list[Bulgu] = []
    for tur in ("sikayet", "talep", "alarm"):
        satirlar = (acik.get(tur) or {}).get("en_eski_acik_kayitlar") or []
        yaslar = [s["yas_gun"] for s in satirlar if s.get("yas_gun") is not None]
        if not yaslar:
            continue
        en_eski = max(yaslar)
        ad = KAYIT_ADI[tur]
        toplam = ((acik.get(tur) or {}).get("toplam_acik") or {}).get(tur)
        if tur == "alarm":
            n = int(toplam) if toplam else len(yaslar)
            seviye = next((sv for en_az, yas, sv in ALARM_BIRIKIM if n >= en_az and en_eski >= yas), None)
            if seviye is None:
                continue
            sonuc.append(Bulgu(
                seviye, "Çok sayıda kapanmamış alarm", f"{n} açık alarm var; en eskisi {_s(en_eski)} gündür açık (alarmlar uzun süre kapanmıyor).", "acik_kayitlar",
                "Kapanmayan alarm ya kalıcı bir arızayı ya da kapatılması unutulmuş kaydı gösterir; birikim izleme gürültüsü yaratır ve SLA raporlamasını bozar.",
                "Bu alarmların hâlâ geçerli olup olmadığını belirleyin: kalıcı arıza ise kök neden talebi açın, değilse kayıtları kapatın.", "Açık alarm sayısının belirgin azalması.",
            ))  # fmt: skip
            continue
        seviye = next((sv for esik, sv in ACIK_ESIK[tur] if en_eski >= esik), None)
        if seviye is None:
            continue
        alt = ACIK_ESIK[tur][-1][0]
        eski = sum(1 for y in yaslar if y >= alt)
        kanit = f"En eski açık {ad} {_s(en_eski)} gündür açık; incelenen en eski {len(yaslar)} açık {ad} kaydından {eski} tanesi {alt:.0f} günden eski." + (f" Toplam açık {ad}: {toplam}." if toplam else "")
        sonuc.append(Bulgu(
            seviye, f"Uzun süredir açık {ad} kayıtları", kanit, "acik_kayitlar", f"Bekleyen {ad} kaydı müşteri tarafında güven kaybına ve SLA ihlaline yol açar.",
            f"Bekleyen {ad} kayıtlarının sahibini ve bekleme nedenini belirleyin; müşteriye durum bilgisi verin.", f"{alt:.0f} günü aşan açık {ad} kalmaması.",
        ))  # fmt: skip
    return sonuc


def devre_kurali(dev: dict) -> list[Bulgu]:
    """Her devrenin EN GUNCEL (yeterli olcum saati olan) donemini degerlendirir; TUM satirlari tarar (eski surum ilk 4 satira bakip 3. ve sonraki devreleri kaciriyordu),
    ayni devreyi iki ay ust uste saymaz. TUM bulgular doner: onem sirasi, esitlikte en dusuk erisilebilirlik once. Kac tanesinin gosterilecegini cagiran sinirlar
    (DEVRE_BULGU_EN_COK) ve kesileni 'eksik veri'ye yazar; sessizce atilmaz."""
    guncel: dict[str, dict] = {}
    for o in dev.get("olcumler") or []:
        if o.get("erisilebilirlik") is None and o.get("paket_kaybi") is None:
            continue
        if o.get("olcum_saati") is not None and o["olcum_saati"] < DEVRE_EN_AZ_SAAT:
            continue
        if o["ci"] not in guncel or o["donem"] > guncel[o["ci"]]["donem"]:
            guncel[o["ci"]] = o
    adaylar: list[tuple[float, Bulgu]] = []  # (erisilebilirlik, bulgu): esit onemde en kotu erisilebilirlik once
    for o in guncel.values():
        e, k = o.get("erisilebilirlik"), o.get("paket_kaybi")
        if e is not None and e <= 0.0 and (k is None or k < 0.5):
            adaylar.append((e, Bulgu(
                "orta", "Devre ölçümü tutarsız", f"{o['ci']} devresi {o['donem']}: erişilebilirlik %0 görünüyor ama paket kaybı " + (f"%{_s(k * 100, 3)}" if k is not None else "bilinmiyor") + "; ölçüm verisi doğrulanmalı.", "devre_performansi",
                "Tam kesinti ile düşük paket kaybı bir arada olamaz: ya ölçüm kaynağı hatalı ya da hat gerçekten sorunlu; ikisi de rapora yansır.", f"{o['ci']} için ölçüm kaynağını ve kesinti kayıtlarını karşılaştırın.", "Erişilebilirlik ve paket kaybı değerlerinin tutarlı olması.",
            )))  # fmt: skip
        elif e is not None and e < ERISIM_ORTA:
            adaylar.append((e, Bulgu(
                "yuksek" if e < ERISIM_YUKSEK else "orta", "Devre erişilebilirliği hedefin altında",
                f"{o['ci']} devresi {o['donem']}: erişilebilirlik %{_s(e * 100, 3)}" + (f", paket kaybı %{_s(k * 100, 3)}" if k is not None else "") + ".", "devre_performansi",
                "Düşük erişilebilirlik SLA ihlali ve müşteri şikayeti riski taşır.", f"{o['ci']} için kesinti kayıtlarını ve kalite metriklerini (gecikme, jitter, paket kaybı) inceleyin.", "Erişilebilirliğin %99,9 üzerine çıkması.",
            )))  # fmt: skip
        elif k is not None and k >= KAYIP_ORTA:
            adaylar.append((1.0 if e is None else e, Bulgu(
                "orta", "Devrede paket kaybı yüksek", f"{o['ci']} devresi {o['donem']}: paket kaybı %{_s(k * 100, 3)}.", "devre_performansi",
                "Paket kaybı ses/video ve uygulama performansını bozar.", f"{o['ci']} için hat kalitesini ve yük durumunu inceleyin.", "Paket kaybının %1'in altına inmesi.",
            )))  # fmt: skip
    adaylar.sort(key=lambda x: (SEVIYE_SIRASI[x[1].seviye], x[0]))
    return [b for _, b in adaylar]


def detay_kurali(d: dict, bugun: date) -> list[Bulgu]:
    sonuc = []
    u = d.get("erken_uyari") or {}
    if u.get("seviye") in ("kritik", "yuksek"):
        nedenler = "; ".join(u.get("nedenler", [])[:3])
        sonuc.append(Bulgu(
            "yuksek" if u["seviye"] == "kritik" else "orta", f"Erken uyarı seviyesi {'kritik' if u['seviye'] == 'kritik' else 'yüksek'} (puan {u['puan']})", nedenler or "Erken uyarı sinyali var.", "musteri_detayi",
            "Erken uyarı, müşteri aramadan önce dikkat gerektiren sinyallerin birikmesidir.", "Müşteriyi proaktif arayıp durumu ve planlanan aksiyonları paylaşın.", "Erken uyarı puanının düşmesi.",
        ))  # fmt: skip
    if not d.get("rapor_muaf"):
        # Gonderildi sayilir: beklenen donem YA DA daha yenisi icin en az bir gonderilmis satir (cok birimli ailelerde satir sirasi / sayisi sonucu degistirmesin;
        # arac yalniz son 6 satiri doner). Beklenen donem ay basinda 2 ay oncesidir (bkz. RAPOR_SON_GUN): 1 Aralik'ta Kasim raporu henuz zamani gelmemis, 153/193 musteriye yanlis alarm veriyordu.
        beklenen = _beklenen_rapor_donemi(bugun)
        if not any(r.get("gonderildi") and r["donem"] >= beklenen for r in d.get("son_raporlar", [])):
            sonuc.append(Bulgu(
                "orta", "Aylık rapor gönderilmemiş", f"{beklenen} dönemi için gönderilmiş aylık rapor görünmüyor.", "musteri_detayi",
                "Eksik aylık rapor takip belgesinde boşluk ve müşteriyle iletişim kopukluğu yaratır.", "Aylık raporu hazırlayıp gönderin (Aylık Rapor).", "Rapor durumunun 'gönderildi' olması.",
            ))  # fmt: skip
    return sonuc


def portfoy_kurali(kod: str, ozet: dict, alarm_liste: dict) -> list[Bulgu]:
    """Portfoye gore konum. 'Ilk 5' siralamalari kucuk portfoyde anlamsizdir (PORTFOY_EN_AZ altinda herkes ilk 5'te): orada aranmaz. Erken uyari seviyesi 'normal'
    olan musteri (puan 1-14) 'en riskli' sayilmaz; 'izleme' seviyesi dusuk, 'yuksek' / 'kritik' orta onemdedir."""
    sonuc: list[Bulgu] = []
    if ozet.get("musteri", 0) < PORTFOY_EN_AZ:
        return sonuc
    riskli = {r["musteri"]: r for r in ozet.get("en_riskli", [])}
    if kod in riskli and riskli[kod].get("seviye") != "normal":
        r = riskli[kod]
        sonuc.append(Bulgu(
            "orta" if r["seviye"] in ("kritik", "yuksek") else "dusuk", "Portföyün en riskli müşterilerinden",
            f"Erken uyarı puanı {r['puan']} ({UYARI_ADI.get(r['seviye'], r['seviye'])}); portföyün en riskli 5 müşterisi arasında ({ozet['musteri']} müşteri içinde).", "portfoy_ozeti",
            "Portföy içinde öncelik sırasında üst sıradadır; kaynak ayırmak gerekir.", "Haftalık takip listesine alın.", "Portföy risk sıralamasında gerilemesi.",
        ))  # fmt: skip
    sira = [s["musteri"] for s in alarm_liste.get("satirlar", [])]
    if kod in sira[:5]:
        s = alarm_liste["satirlar"][sira.index(kod)]
        if s["acik"]["alarm"] >= ACIK_ALARM_EN_AZ:  # hepsi 0 / birkac iken "ilk 5'te" demek anlamsiz
            sonuc.append(Bulgu(
                "dusuk", "Açık alarm sayısında portföyün ilk 5'inde", f"{s['acik']['alarm']} açık alarm ile portföyde {sira.index(kod) + 1}. sırada.", "musteri_listesi",
                "Yüksek açık alarm yükü operasyonel risk ve izleme yükü demektir.", "Açık alarmların CI bazında kümelenip kümelenmediğine bakın.", "Açık alarm sayısının düşmesi.",
            ))  # fmt: skip
    return sonuc


# --- orkestrasyon ----------------------------------------------------------------------------------------------------------------
def _cagir(s: Sonuc, b: araclar.Baglam, arac: str, girdi: dict | None = None) -> dict:
    """Araci calistirir ve iz kaydi (arac, girdi, sonuc ozeti, sure) tutar: arayuzde 'adimlar' olarak gorunur, ajanin izi ile ayni bicim."""
    girdi = girdi or {}
    t0 = time.monotonic()
    cikti = araclar.calistir(b, arac, girdi)
    s.adimlar.append({"tur": "arac", "arac": arac, "girdi": json.dumps({k: v for k, v in girdi.items() if k != "musteri"}, ensure_ascii=False) if len(girdi) > ("musteri" in girdi) else "{}",
                      "sonuc": araclar.ozet(cikti), "hata": "hata" in cikti, "ms": round((time.monotonic() - t0) * 1000)})  # fmt: skip
    return cikti


def _alinamayanlar(s: Sonuc, adlar: list[str]) -> None:
    """Hata veren araclari 'Eksik veri'ye yazar: sessizce yutulursa 'bulgu yok / normal sinirlar icinde' sahte guvence verirdi."""
    tekil = list(dict.fromkeys(KAYNAK_ADI.get(a, a) for a in adlar))
    if tekil:
        s.veri_eksik = True
        s.eksik.append("Şu veriler alınamadı, ilgili kontroller yapılamadı: " + ", ".join(tekil) + ".")


def musteri_analizi(b: araclar.Baglam, c: Customer) -> Sonuc:
    """Tek musterinin tam analizi: ajanin araclarini sabit planla cagirir, kurallari uygular."""
    kod = b.musteri_kodu(c)
    s = Sonuc(kod=kod)
    hatali: list[str] = []

    def cagri(ad: str, g: dict | None = None, *, musteri: bool = True) -> dict:
        cikti = _cagir(s, b, ad, {**({"musteri": kod} if musteri else {}), **(g or {})})
        if "hata" in cikti:
            hatali.append(ad)
        return cikti

    d = cagri("musteri_detayi")
    if "hata" in d:
        s.yapilamadi = True
        s.eksik.append("Müşteri detayı alınamadı; analiz yapılamadı.")
        s.ozet_satiri = f"{kod}: müşteri verisi alınamadığı için analiz yapılamadı."
        return s
    s.bulgular += detay_kurali(d, b.bugun)
    for tur in ("sikayet", "alarm", "talep"):
        tr = cagri("kayit_trendi", {"tur": tur, "periyot": "ay", "adet": TREND_AY + 1})  # +1: icinde bulunulan (kismi) ay da doner; TREND_AY tam ay eksiksiz gelsin
        if "hata" not in tr:
            s.bulgular += trend_kurali(tur, tr.get("donemler", []), b.bugun)
    ci = cagri("ci_kirilimi", {"tur": "alarm", "adet": 5})
    if "hata" not in ci:
        s.bulgular += ci_kurali(ci)
    for tur in ("sikayet", "talep"):  # alarm kategorisi (tek deger) bilgi tasimaz; sikayet ve talep kategorileri ise anlamlidir
        k = cagri("kategori_dagilimi", {"tur": tur, "adet": 3})
        if "hata" not in k:
            s.bulgular += kategori_kurali(k, tur)
    acik = {tur: cagri("acik_kayitlar", {"tur": tur, "adet": 5}) for tur in ("sikayet", "talep", "alarm")}  # tur basina: alarmlar en eski listeyi doldurup sikayet / talebi gizlemesin
    s.bulgular += acik_kurali({t: v for t, v in acik.items() if "hata" not in v})
    dev = cagri("devre_performansi")
    if "hata" not in dev:
        if not dev.get("olcumler"):
            s.eksik.append("Devre performans verisi yok (raporlanan devre tanımlı değil ya da ölçüm gelmedi).")
        if dev.get("devre_sayisi", 0) > araclar.DEVRE_EN_COK:
            s.eksik.append(f"Tanımlı devre sayısı {dev['devre_sayisi']}; yalnız ilk {araclar.DEVRE_EN_COK} devre değerlendirildi.")
        devre_bulgulari = devre_kurali(dev)
        s.bulgular += devre_bulgulari[:DEVRE_BULGU_EN_COK]
        if len(devre_bulgulari) > DEVRE_BULGU_EN_COK:
            s.eksik.append(f"{len(devre_bulgulari)} devre bulgusundan en önemli {DEVRE_BULGU_EN_COK} tanesi gösteriliyor.")
    ozet = cagri("portfoy_ozeti", musteri=False)
    alarm = cagri("musteri_listesi", {"sirala": "alarm", "adet": 10}, musteri=False)
    if "hata" not in ozet and "hata" not in alarm:
        s.bulgular += portfoy_kurali(kod, ozet, alarm)
    if not (d.get("skor_kriterleri") or d.get("skor")):
        s.eksik.append("Final skor / kriter dökümü yok.")
    _alinamayanlar(s, hatali)
    s.bulgular.sort(key=lambda x: SEVIYE_SIRASI[x.seviye])
    bas = f"{kod} ({d.get('segment') or '—'}" + (f", {d['sektor']}" if d.get("sektor") else "") + (f", final skor {_s(d['skor'])}" if d.get("skor") else "") + ")"
    if s.bulgular:
        s.ozet_satiri = f"{bas}: {_dagilim(s.bulgular)}. En önemlisi: {s.bulgular[0].baslik}." + (" Bazı veriler alınamadı (Eksik veri bölümüne bakın)." if hatali else "")
    elif hatali:
        s.ozet_satiri = f"{bas}: eşiği aşan bir bulgu yok, ancak bazı veriler alınamadığı için bazı kontroller yapılamadı (Eksik veri bölümüne bakın)."
    else:
        s.ozet_satiri = f"{bas}: eşiği aşan bir bulgu yok; kayıt hacmi, trend ve açık kayıtlar normal sınırlar içinde."
    return s


def portfoy_analizi(b: araclar.Baglam) -> Sonuc:
    """Portfoy analizi: risk dagilimi, en riskli musteriler, acik alarm yogunlugu, ekip yuku."""
    s = Sonuc(kod="Portföy")
    ozet = _cagir(s, b, "portfoy_ozeti")
    if "hata" in ozet or not ozet.get("musteri"):
        s.yapilamadi = True
        s.eksik.append("Görebildiğiniz müşteri yok ya da portföy özeti alınamadı.")
        s.ozet_satiri = "Analiz edilecek müşteri bulunamadı."
        return s
    risk = _cagir(s, b, "erken_uyari_listesi", {"adet": 8})
    alarm = _cagir(s, b, "musteri_listesi", {"sirala": "alarm", "adet": 10})
    ekip = _cagir(s, b, "ekip_yuku")
    hatali = [ad for ad, c in (("erken_uyari_listesi", risk), ("musteri_listesi", alarm), ("ekip_yuku", ekip)) if "hata" in c]
    eu = ozet.get("erken_uyari", {})
    kritik, yuksek = eu.get("kritik", 0), eu.get("yuksek", 0)
    if kritik or yuksek:
        satirlar = [f"{r['musteri']} (puan {r['puan']}, {UYARI_ADI.get(r['seviye'], r['seviye'])})" for r in (risk.get("satirlar") or [])[:5]]
        s.bulgular.append(Bulgu(
            "yuksek" if kritik >= 3 else "orta", f"{kritik} kritik, {yuksek} yüksek erken uyarılı müşteri", ("En yüksek puanlılar: " + ", ".join(satirlar) + ".") if satirlar else "Ayrıntı listesi alınamadı.", "erken_uyari_listesi",
            "Birden çok müşterideki eş zamanlı sinyal, ortak bir altyapı sorununa ya da kaynak yetersizliğine işaret edebilir.", "Önce kritik müşterileri arayıp durum bilgisi verin; ortak bir arıza kaynağı olup olmadığını kontrol edin.", "Kritik sayısının azalması.",
        ))  # fmt: skip
    ac = ozet.get("acik", {})
    liste = alarm.get("satirlar", [])
    ust = sum(x["acik"]["alarm"] for x in liste[:5])
    if ozet["musteri"] >= PORTFOY_EN_AZ and ac.get("alarm", 0) >= 50 and ust / max(1, ac["alarm"]) >= 0.5:  # kucuk portfoyde ilk 5 payi zaten buyuktur
        s.bulgular.append(Bulgu(
            "orta", "Açık alarmlar birkaç müşteride toplanıyor", f"Toplam {ac['alarm']} açık alarmın %{_s(ust / ac['alarm'] * 100, 0)} kadarı ilk 5 müşteride ({', '.join(x['musteri'] for x in liste[:5])}).", "musteri_listesi",
            "Yoğunlaşma, az sayıda müşterinin operasyonel yükü domine ettiğini gösterir.", "Bu müşteriler için CI bazlı inceleme yapın (müşteri analizini ayrıca çalıştırın).", "İlk 5 payının düşmesi.",
        ))  # fmt: skip
    if "hata" not in ekip and ekip.get("tamlar"):
        yuk = sorted(ekip["tamlar"], key=lambda x: -x["doluluk"])
        if len(yuk) == 1 and yuk[0]["doluluk"] >= YUK_ES:  # personel gorunumu: yalniz kendi satiri -> "dengesiz" degil, kendi yuku
            s.bulgular.append(Bulgu(
                "orta", "İş yükü kapasitenin üzerinde", f"Doluluk %{_s(yuk[0]['doluluk'] * 100, 0)} (kapasite modeli demo parametreleriyle; yön gösterir).", "ekip_yuku",
                "Kapasitenin üzerindeki yük kalite ve erişilebilirliği düşürür, tükenme riski artırır.", "Yöneticinizle yük dengelemesini konuşun (Yönetim > Utilizasyon > Kapasite Modeli).", "Doluluğun %100'ün altına inmesi.",
            ))  # fmt: skip
        elif len(yuk) > 1 and yuk[0]["doluluk"] >= YUK_ES and yuk[0]["doluluk"] >= 1.25 * yuk[-1]["doluluk"]:
            s.bulgular.append(Bulgu(
                "orta", "Ekip yükü dengesiz", f"En yüklü {yuk[0]['tam']} doluluk %{_s(yuk[0]['doluluk'] * 100, 0)}; en az yüklü {yuk[-1]['tam']} %{_s(yuk[-1]['doluluk'] * 100, 0)}.", "ekip_yuku",
                "Aşırı yüklü TAM'da kalite ve erişilebilirlik düşer, tükenme riski artar (kapasite modeli demo parametreleriyle; yön gösterir).", "Yönetim > Utilizasyon > Kapasite Modeli'nde dengeleme önerisine bakın.", "Doluluk farkının ±%10 bandına inmesi.",
            ))  # fmt: skip
    if ekip.get("ekip") is None and "hata" not in ekip:
        s.eksik.append("Ekip yükü yalnız yönetici görünümünde ayrıntılıdır.")
    _alinamayanlar(s, hatali)
    s.bulgular.sort(key=lambda x: SEVIYE_SIRASI[x.seviye])
    if s.bulgular:
        s.ozet_satiri = f"{ozet['musteri']} müşteri; {_dagilim(s.bulgular)}. En önemlisi: {s.bulgular[0].baslik}." + (" Bazı veriler alınamadı (Eksik veri bölümüne bakın)." if hatali else "")
    else:
        s.ozet_satiri = f"{ozet['musteri']} müşteri; eşiği aşan portföy bulgusu yok." + (" Bazı veriler alınamadığı için bazı kontroller yapılamadı (Eksik veri bölümüne bakın)." if hatali else "")
    return s


# --- rapor metni -----------------------------------------------------------------------------------------------------------------
def rapor_metni(s: Sonuc) -> str:
    """Bulgulardan Ozet / Bulgular / Riskler / Oneriler / Eksik veri raporu (deterministik; model yok)."""
    if s.yapilamadi:  # ana veri yok: "bulgu yok / izleme duzenini surdurun" demek sahte guvence olur
        satir = ["## Özet", s.ozet_satiri, "", "## Bulgular", "- Analiz yapılamadı.", "", "## Riskler", "- Veri alınamadığı için risk değerlendirmesi yapılamadı.", "", "## Öneriler", "- Birkaç dakika sonra analizi yeniden çalıştırın; sorun sürerse sistem yöneticisine bildirin.", "", "## Eksik veri / belirsizlik"]
        return "\n".join(satir + [f"- {e}" for e in s.eksik])
    satir = ["## Özet", s.ozet_satiri, "", "## Bulgular"]
    if s.bulgular:
        satir += [f"- **[{SEVIYE_ADI[x.seviye]}] {x.baslik}** — {x.kanit} (kaynak: {KAYNAK_ADI.get(x.kaynak, x.kaynak)})" for x in s.bulgular]
    else:
        satir.append("- Eşiği aşan bulgu yok.")
    onemli = [x for x in s.bulgular if x.seviye in ("yuksek", "orta")]
    satir += ["", "## Riskler"] + ([f"{i}. **{x.baslik}:** {x.risk}" for i, x in enumerate(onemli, 1)] or ["- Belirgin risk saptanmadı."])
    satir += ["", "## Öneriler"]
    if s.bulgular:
        satir += [f"- **[{SEVIYE_ADI[x.seviye]}]** {x.eylem}" + (f" İzleme ölçütü: {x.izleme}" if x.izleme else "") for x in s.bulgular]
    elif s.veri_eksik:
        satir.append("- Alınamayan veriler nedeniyle bazı kontroller yapılamadı; birkaç dakika sonra analizi yeniden çalıştırın.")
    else:
        satir.append("- Mevcut izleme düzenini sürdürün.")
    satir += ["", "## Eksik veri / belirsizlik"] + ([f"- {e}" for e in s.eksik] or ["- Belirgin eksik yok."])
    satir.append("- Eşikler kalibre edilmemiştir; bulgular kural tabanlıdır ve sayısal kanıtla birlikte okunmalıdır.")
    return "\n".join(satir)


YORUM_EN_COK_BULGU = 4
YORUM_SATIR_SINIRI = 200


def yorum_girdisi(s: Sonuc) -> str:
    """Yerel modele gidecek KISA girdi (yavas CPU'da prompt ~4 token/sn: 100 token ~25 sn): ozet + yalniz yuksek / orta bulgular (en cok 4; yoksa ilk 3),
    tek satir her biri. Dusuk oncelikli bulgular modele gitmez: gurultu olur, sureyi uzatir ve kucuk model farkli bulgulari birbirine karistirir."""
    secili = [x for x in s.bulgular if x.seviye != "dusuk"][:YORUM_EN_COK_BULGU] or s.bulgular[:3]
    satirlar = [s.ozet_satiri] + [f"- [{SEVIYE_ADI[x.seviye]}] {x.baslik}: {x.kanit}"[:YORUM_SATIR_SINIRI].rstrip() for x in secili]
    metin = "\n".join(satirlar)
    return _UZUN_CI.sub(lambda e: e.group(0)[:20] + "…", metin)  # nw_li_... CI adlari cok token yer; modele ilk 20 karakter yeter

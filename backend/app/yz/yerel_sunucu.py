# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""YEREL YZ UYGULAMASININ (llama.cpp llama-server) YASAM DONGUSU. 2026-11-29: panel sunucusunda GPU yok ve 4 vCPU var; model calisirken
islemciyi doldurur. Bu yuzden uygulama ACIK BIRAKILMAZ: ihtiyac olunca (YZ yorumu istendiginde) panel baslatir, bosta kalinca durdurur.
  * EN DUSUK islemci onceligi (IDLE): panel sureci servis sarmalayicisi tarafindan zaten BelowNormal calistirilir; model ayni seviyede (BelowNormal) olsaydi panelle
    esit yarisir, ustune her normal oncelikli is ikisini birden aç birakirdi (2026-12-01: canli panel yavaslayip erisilemedi). Idle ile model YALNIZ bosta islemciyi kullanir
  * az sayida is parcacigi (varsayilan 3 / 4 vCPU): bir cekirdek panele kalir
  * kucuk baglam (varsayilan 2048) + tek yuva (-np 1): bellek ve hazirlik suresi azalir; ayni sistem istemi onbellekten gelir (--cache-prompt)
  * Windows is nesnesi (KILL_ON_JOB_CLOSE): panel kapansa / cokse bile uygulama onunla birlikte kapanir, yetim kalmaz
Panel yalniz AYARLIYSA yonetir; ayar yoksa (Ollama / LM Studio / baska makine) hicbir sey baslatmaz, yalniz adrese baglanir.

Ayarlar (backend/.env):
  TAMLIFE_YZ_YEREL_UYGULAMA       llama-server.exe yolu           (ikisi birden ayarliysa panel yonetir; adres bu makine olmali)
  TAMLIFE_YZ_YEREL_MODEL_DOSYASI  .gguf model dosyasi yolu
  TAMLIFE_YZ_YEREL_IPLIK          is parcacigi sayisi (varsayilan 3)
  TAMLIFE_YZ_YEREL_BAGLAM         baglam uzunlugu, token (varsayilan 2048)
  TAMLIFE_YZ_BOSTA_DK             bosta kalinca kapanma suresi, dakika (varsayilan 10; 0 = acik kalir)
  TAMLIFE_YZ_BASLATMA_SN          model yuklenmesini bekleme suresi (varsayilan 180)
"""

from __future__ import annotations

import atexit
import contextlib
import logging
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import urlsplit

from app.dil import m
from app.ortak import UygulamaHatasi
from app.yz import saglayici

KAYIT = logging.getLogger("tamlife.yz")
VARSAYILAN_IPLIK = 3
VARSAYILAN_BAGLAM = 2048
VARSAYILAN_BOSTA_DK = 10.0
VARSAYILAN_BASLATMA_SN = 180.0
ONCELIK_SINIFI = 0x00000040  # IDLE_PRIORITY_CLASS (BelowNormal 0x4000 degil: panel zaten BelowNormal)
CREATE_NO_WINDOW = 0x08000000

_KILIT = threading.RLock()
_SAYAC_KILIT = threading.Lock()
_surec: subprocess.Popen | None = None
_is_nesnesi: object | None = None  # Windows is nesnesi tutacagi (kapanirken surec de kapanir); modul omru boyunca acik kalmali
_kullanan = 0
_son_kullanim = time.monotonic()
_bekci: threading.Thread | None = None


def _ortam(ad: str) -> str:
    return (os.environ.get(ad) or "").strip()


def _sayi(ad: str, varsayilan: float, alt: float) -> float:
    try:
        return max(alt, float(_ortam(ad))) if _ortam(ad) else varsayilan
    except ValueError:
        return varsayilan


def _uygulama() -> Path | None:
    yol = _ortam("TAMLIFE_YZ_YEREL_UYGULAMA")
    return Path(yol) if yol else None


def _model_dosyasi() -> Path | None:
    yol = _ortam("TAMLIFE_YZ_YEREL_MODEL_DOSYASI")
    return Path(yol) if yol else None


def yonetiliyor() -> bool:
    """Panel uygulamayi kendisi baslatip durdurabilir mi: iki yol ayarli, dosyalar var, adres bu makinede."""
    exe, model = _uygulama(), _model_dosyasi()
    return bool(exe and model and exe.is_file() and model.is_file() and saglayici.adres() and saglayici.bu_makinede())


def kok_adres() -> str:
    """Saglik ucunun adresi: ayarlanan adresten /v1 atilir (llama-server /health kokte)."""
    a = saglayici.adres()
    return a.removesuffix("/v1")


def saglikli(zaman_asimi: float = 2.0) -> bool:
    """Uygulama istek alabilir durumda mi (model yuklenirken 503 doner -> False). Ollama / LM Studio da kokte 200 doner ya da /v1/models kullanir."""
    if not saglayici.adres():
        return False
    for yol in ("/health", "/v1/models"):
        try:
            with urllib.request.urlopen(urllib.request.Request(kok_adres() + yol), timeout=zaman_asimi) as r:
                if r.status == 200:
                    return True
        except urllib.error.HTTPError as e:
            if e.code == 503:
                return False  # model yukleniyor
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return False
    return False


def durum() -> dict[str, bool]:
    """Arayuze: panel yonetiyor mu, uygulama su an calisiyor mu. YONETILEN uygulama icin AG YOKLAMASI YAPMAZ, kendi surecine bakar: Windows'ta kapali yerel porta baglanma
    ~2 sn surer, her /yz/durum cagrisi (cekmece her acildiginda) bu kadar bloklanirdi (gercek olcumde yakalandi). Yonetilmeyen (Ollama, baska makine) icin kisa (0.3 sn) yoklama."""
    yonetilen = yonetiliyor()
    if yonetilen:
        calisiyor = _surec is not None and _surec.poll() is None
    else:
        calisiyor = saglikli(0.3) if saglayici.adres() else False
    return {"yonetilen": yonetilen, "calisiyor": calisiyor}


# --- surec ---------------------------------------------------------------------------------------------------------------------------
def _is_nesnesine_bagla(surec: subprocess.Popen) -> None:
    """Windows: sureci KILL_ON_JOB_CLOSE is nesnesine koyar; panel sureci biterse uygulama da biter. En iyi caba (basarisizlik bildirilir, devam edilir)."""
    global _is_nesnesi
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        class Temel(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD), ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]  # fmt: skip

        class GirisCikis(ctypes.Structure):
            _fields_ = [(ad, ctypes.c_uint64) for ad in ("a", "b", "c", "d", "e", "f")]

        class Genis(ctypes.Structure):
            _fields_ = [("Basic", Temel), ("Io", GirisCikis), ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]  # fmt: skip

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
        k.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        k.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        is_nesnesi = k.CreateJobObjectW(None, None)
        bilgi = Genis()
        bilgi.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not is_nesnesi or not k.SetInformationJobObject(is_nesnesi, 9, ctypes.byref(bilgi), ctypes.sizeof(bilgi)) or not k.AssignProcessToJobObject(is_nesnesi, int(surec._handle)):  # type: ignore[attr-defined]
            raise OSError(ctypes.get_last_error())
        _is_nesnesi = is_nesnesi
    except Exception:  # noqa: BLE001 - en iyi caba: is nesnesi kurulamazsa uygulama yine de calisir (panel kapaninca elle kapatilir)
        KAYIT.warning("yerel YZ uygulamasi is nesnesine baglanamadi; panel kapanirsa uygulama elle kapatilmali", exc_info=True)


def _komut() -> list[str]:
    exe, model = _uygulama(), _model_dosyasi()
    assert exe is not None and model is not None
    u = saglayici.adres()
    port = urlsplit(u).port or 8088
    return [
        str(exe), "-m", str(model), "--host", "127.0.0.1", "--port", str(port), "-c", str(int(_sayi("TAMLIFE_YZ_YEREL_BAGLAM", VARSAYILAN_BAGLAM, 512))),
        "-t", str(int(_sayi("TAMLIFE_YZ_YEREL_IPLIK", VARSAYILAN_IPLIK, 1))), "-np", "1", "--cache-prompt", "--no-slots",
    ]  # fmt: skip


def _baslat() -> subprocess.Popen:
    exe = _uygulama()
    assert exe is not None
    try:
        kayit = (exe.parent.parent / "llama-server.log").open("wb")  # her baslatmada sifirlanir; model istemleri degil, yalniz sunucu durumu yazar
    except OSError:
        kayit = None
    try:
        surec = subprocess.Popen(
            _komut(), cwd=str(exe.parent), stdin=subprocess.DEVNULL, stdout=kayit or subprocess.DEVNULL, stderr=subprocess.STDOUT,
            creationflags=(ONCELIK_SINIFI | CREATE_NO_WINDOW) if sys.platform == "win32" else 0,
        )  # fmt: skip
    finally:
        if kayit is not None:
            kayit.close()  # alt surec kendi kopyasini tutar
    _is_nesnesine_bagla(surec)
    return surec


def hazirla(bekle: float | None = None, iptal: Callable[[], bool] | None = None) -> None:
    """Uygulamanin istek almaya hazir olmasini saglar: calisiyorsa hemen doner; panel yonetiyorsa baslatir ve model yuklenene kadar bekler
    (yuzlerce MB'lik dosya diskten okunur: 10-60 sn). Yonetilmiyorsa ve ulasilamiyorsa 502. iptal: True donerse beklemeyi birakir."""
    global _surec
    if iptal is not None and iptal():
        return  # iptal edilmis is uygulamayi ne yoklar ne baslatir
    _dokun()
    if saglikli():
        return
    if not yonetiliyor():
        raise UygulamaHatasi(502, m("Yerel YZ servisine ulaşılamadı (uygulama çalışıyor mu?)", "Could not reach the local AI service (is the application running?)"))
    sinir = time.monotonic() + (bekle if bekle is not None else _sayi("TAMLIFE_YZ_BASLATMA_SN", VARSAYILAN_BASLATMA_SN, 10))
    with _KILIT:
        if iptal is not None and iptal():
            return  # saglik yoklamasi sirasinda gelen iptal: iptal isleyicisi durdur()'u cagirmis olabilir, ardindan baslatilan surec yetim kalirdi
        if _surec is None or _surec.poll() is not None:
            KAYIT.info("yerel YZ uygulamasi baslatiliyor")
            _surec = _baslat()
        _bekciyi_baslat()
    while time.monotonic() < sinir:
        if iptal is not None and iptal():
            return
        if _surec is not None and _surec.poll() is not None:
            raise UygulamaHatasi(502, m("Yerel YZ uygulaması başlatılamadı (model dosyası ya da bellek yetersiz olabilir; sunucu günlüğüne bakın).", "The local AI application could not start (model file or memory may be insufficient; see the server log)."))
        if saglikli():
            _dokun()
            return
        time.sleep(1.5)
    raise UygulamaHatasi(502, m("Yerel YZ modeli zamanında yüklenemedi; birkaç dakika sonra yeniden deneyin.", "The local AI model did not load in time; retry in a few minutes."))


def durdur(*, en_cok_kullanan: int | None = None) -> bool:
    """Panelin baslattigi uygulamayi kapatir (baskasinin baslattigina dokunmaz). Kapatildiysa True.
    en_cok_kullanan: o an bu sayidan FAZLA istek uygulamayi kullaniyorsa dokunmaz (iptal edilen isin kendi istegi 1 sayilir; baska islerin istegi de suruyorsa kesilmesin)."""
    global _surec
    with _KILIT:
        if en_cok_kullanan is not None:
            with _SAYAC_KILIT:
                if _kullanan > en_cok_kullanan:
                    return False
        s, _surec = _surec, None
    if s is None or s.poll() is not None:
        return False
    s.terminate()
    try:
        s.wait(timeout=10)
    except subprocess.TimeoutExpired:
        s.kill()
    KAYIT.info("yerel YZ uygulamasi durduruldu")
    return True


def _dokun() -> None:
    global _son_kullanim
    _son_kullanim = time.monotonic()


@contextlib.contextmanager
def kullanimda() -> Iterator[None]:
    """Bir model istegi suresince uygulamanin bosta sayilmamasini saglar (istek bitince bosta sayaci yeniden baslar)."""
    global _kullanan
    with _SAYAC_KILIT:
        _kullanan += 1
    _dokun()
    try:
        yield
    finally:
        with _SAYAC_KILIT:
            _kullanan -= 1
        _dokun()


def _bekciyi_baslat() -> None:
    global _bekci
    if _bekci is not None and _bekci.is_alive():
        return
    _bekci = threading.Thread(target=_bekle, name="yz-bosta-bekci", daemon=True)
    _bekci.start()


def kapanmali_mi() -> bool:
    """Uygulama bosta kalma suresini asti mi (istek isliyorsa ya da TAMLIFE_YZ_BOSTA_DK=0 ise asla)."""
    dk = _sayi("TAMLIFE_YZ_BOSTA_DK", VARSAYILAN_BOSTA_DK, 0)
    with _SAYAC_KILIT:
        mesgul = _kullanan > 0
    return dk > 0 and not mesgul and time.monotonic() - _son_kullanim > dk * 60


def _bekle() -> None:
    """Bosta kalan uygulamayi kapatir (bellek ve islemci geri doner)."""
    while True:
        time.sleep(30)
        if _surec is None:
            return
        if kapanmali_mi():
            durdur()
            return


atexit.register(durdur)

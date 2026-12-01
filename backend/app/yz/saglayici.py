# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""YEREL YZ saglayicisi (2026-11-29 kullanici karari: "YZ yorumlamayi lokale kuracagimiz uygulama ile yapalim, disa bagimli olmayalim, API
ihtiyacimiz olmasin"). llama.cpp server, Ollama, LM Studio, vLLM gibi YEREL calisan uygulamalarin ortak OpenAI uyumlu ucuna
(/v1/chat/completions, arac cagirma destekli) baglanir. Disariya (internet / bulut API) hicbir veri gitmez; anahtar gerekmez.
Yeni bagimlilik yok (standart kutuphane). Ajan ve metin uretimi dahili olarak Anthropic bicimli bloklarla (content: text / tool_use / tool_result)
calisir; bu modul o bicimi OpenAI mesajlarina cevirir ve yaniti ayni bicime geri cevirir.

Ayarlar (ortam degiskeni, backend/.env):
  TAMLIFE_YZ_YEREL_ADRES     yerel uygulamanin adresi, ornek http://127.0.0.1:8088 (llama-server) ; :11434 (Ollama) ; :1234 (LM Studio); /v1 yoksa eklenir
  TAMLIFE_YZ_YEREL_MODEL     uygulamanin sundugu model adi (llama-server icin herhangi bir ad) - gerekli
  TAMLIFE_YZ_YEREL_ANAHTAR   (istege bagli) sunucu --api-key ile baslatildiysa
  TAMLIFE_YZ_YEREL_CA        (istege bagli) https icin kurum kok sertifikasi .pem
  TAMLIFE_YZ_YEREL_SURE      (istege bagli) cagiran sure VERMEDIGINDE bir model turu icin azami saniye (varsayilan 600; yalniz CPU'da yavas olabilir).
                             Cagiran sure verirse (senkron istekler: 40-120 sn) aynen o kullanilir; yavas modelde istek is parcacigini dakikalarca bloklamaz
  TAMLIFE_YZ_AJAN_MODU       hizli (varsayilan) | ajan. hizli: panel verisi kural tabanli ANINDA analiz edilir (bulgu.py), model yalniz kisa bir yonetici yorumu
                             yazar (GPU'suz / yavas sunucuda kullanilabilir tek yol). ajan: modelin kendisi araclari cagirir (hizli donanim: GPU ya da AVX2'li CPU)
  TAMLIFE_YZ_SENKRON         1 ise tek seferlik senkron YZ cagrilari (SLA ozeti, Radar, RCA yorumu, ceviri yedegi) acilir. Varsayilan: yalniz ajan modunda
                             (hizli donanim); yavas sunucuda bu cagrilar zaman asimina duser, yerlesik ozet / ipucu kullanilir (bkz. onedesk/yz.py)
  TAMLIFE_YZ_YORUM           hizli modda model yorumu: istege_bagli (varsayilan: kural tabanli rapor hemen gelir, yorum yalniz kullanici isteyince uretilir) |
                             otomatik (her analizde) | kapali. Olcum (2026-11-29, 4 vCPU / AVX yok / 2B model): bir yorum 5-8 dk surer ve 3 cekirdegi tutar;
                             bu yuzden her analize otomatik eklenmez
  TAMLIFE_YZ_YORUM_TAHMIN_SN (istege bagli) henuz olcum yokken arayuzde gosterilen tahmini yorum suresi, saniye (4B model: ~660). Olcumler birikince ortanca kullanilir
  Uygulamanin kendisini baslatip durdurma ayarlari icin bkz. yerel_sunucu.py (TAMLIFE_YZ_YEREL_UYGULAMA, _MODEL_DOSYASI, _IPLIK, _BAGLAM, TAMLIFE_YZ_BOSTA_DK)
  TAMLIFE_YZ_YEREL_DUSUNME   (istege bagli) 1 ise "dusunen" modellerin (Qwen3.x ...) gizli akil yurutmesi acik kalir; varsayilan KAPALI
                             (kapali: arac cagirma dongusu cok daha hizli, yanit bos kalmaz; yavas CPU'da fark buyuk)
  TAMLIFE_YZ_AJAN_SURE       (istege bagli) bir analizin azami toplam suresi, saniye (varsayilan 900)
  TAMLIFE_YZ_VERI_MODU       takma | gercek | sayi. Varsayilan: adres bu makineyse (127.0.0.1 / localhost) gercek, degilse takma
                             (veri yerel aga gidiyorsa adlar kodlanir; bkz. takma.py)
Hata metinleri sade; adres ve ham sunucu cevabi kullaniciya gosterilmez.
"""

from __future__ import annotations

import json
import os
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from app.dil import m
from app.ortak import UygulamaHatasi

MODLAR = ("takma", "gercek", "sayi")
YENIDEN_DENEME = (429, 500, 502, 503)
VARSAYILAN_TUR_SURESI = 600.0
VARSAYILAN_AJAN_SURESI = 900.0
SICAKLIK = 0.2  # analiz tutarli olsun: dusuk sicaklik
BU_MAKINE = ("127.0.0.1", "localhost", "::1")


def _ortam(ad: str) -> str:
    return (os.environ.get(ad) or "").strip()


def _sayi(ad: str, varsayilan: float) -> float:
    try:
        return max(30.0, float(_ortam(ad))) if _ortam(ad) else varsayilan
    except ValueError:
        return varsayilan


def adres() -> str:
    """Sohbet ucunun kok adresi (.../v1); ayar yoksa bos."""
    a = _ortam("TAMLIFE_YZ_YEREL_ADRES").rstrip("/")
    return a if not a or a.endswith("/v1") else a + "/v1"


def bu_makinede() -> bool:
    try:
        return (urlsplit(adres()).hostname or "") in BU_MAKINE
    except ValueError:
        return False


def veri_modu() -> str:
    mod = _ortam("TAMLIFE_YZ_VERI_MODU").lower()
    if mod in MODLAR:
        return mod
    return "gercek" if bu_makinede() else "takma"  # veri bu makineden cikmiyorsa adlar kodlanmaz


def ajan_suresi() -> float:
    return _sayi("TAMLIFE_YZ_AJAN_SURE", VARSAYILAN_AJAN_SURESI)


def ajan_modu() -> str:
    """'hizli' (varsayilan: kural tabanli anlik analiz + kisa model yorumu) ya da 'ajan' (model araclari kendisi cagirir)."""
    return "ajan" if _ortam("TAMLIFE_YZ_AJAN_MODU").lower() == "ajan" else "hizli"


def senkron_izin() -> bool:
    """Tek seferlik SENKRON YZ cagrilari (SLA ozeti, Radar, RCA yorumu, ceviri yedegi: istek yaniti 40-120 sn bekler) bu sunucuda calisabilir mi. Yavas donanimda (hizli mod)
    KAPALI: model dakikalar tutar, istek zaman asimina duser ve islemciyi bosuna yorar (ceviri 8000, SLA 3000 token ister); bu is YZ Analizi'nde arka planda ve istek
    uzerine yapilir. Hizli donanimda (ajan modu) ya da TAMLIFE_YZ_SENKRON=1 ile acilir."""
    return ajan_modu() == "ajan" or _ortam("TAMLIFE_YZ_SENKRON") == "1"


def yorum_modu() -> str:
    """Hizli modda model yorumu: 'istege_bagli' (varsayilan) | 'otomatik' | 'kapali'."""
    m = _ortam("TAMLIFE_YZ_YORUM").lower()
    return m if m in ("otomatik", "kapali") else "istege_bagli"


def yorum_istenir_mi(istek: bool | None) -> bool:
    """Bir analizde model yorumu uretilecek mi: kapali -> asla; otomatik -> istek verilmediyse evet; istege_bagli -> yalniz kullanici isterse."""
    mod = yorum_modu()
    if mod == "kapali":
        return False
    return True if (mod == "otomatik" and istek is None) else bool(istek)


def durum() -> dict[str, Any]:
    """Arayuze / MCP'ye: hazir mi (model ayari var mi), hangi model, veri modu, analiz modu, yorum modu ve eksik ayarlar. Hazirlik AYARIN varligidir (sunucunun calistigi ilk istekte anlasilir).
    hizli modda analiz model OLMADAN da calisir; 'hazir' yalniz model yorumunun mumkun olup olmadigini soyler."""
    eksik = [a for a in ("TAMLIFE_YZ_YEREL_ADRES", "TAMLIFE_YZ_YEREL_MODEL") if not _ortam(a)]
    hazir = not eksik
    return {
        "hazir": hazir, "saglayici": "yerel" if hazir else "yerlesik", "model": _ortam("TAMLIFE_YZ_YEREL_MODEL") if hazir else None,
        "mod": veri_modu(), "yerel_makine": bu_makinede() if hazir else None, "eksik": eksik, "ajan_modu": ajan_modu(), "yorum_modu": yorum_modu(),
    }  # fmt: skip


def hazir_olmali() -> dict[str, Any]:
    """Hazirsa durum(); degilse 503 (eksik ayarlar mesajda). Ajan, metin uretimi ve is baslatma ortak kullanir."""
    d = durum()
    if not d["hazir"]:
        raise UygulamaHatasi(503, m("YZ kapalı: ", "AI is disabled: ") + ", ".join(d["eksik"]) + m(" gerekli.", " required."))
    return d


# --- bicim cevirisi (Anthropic bloklari <-> OpenAI mesajlari) ---------------------------------------------------------------------
def mesajlari_cevir(sistem: str, mesajlar: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Dahili mesajlar -> OpenAI mesajlari: sistem istemi, asistan arac cagrilari (tool_calls), arac sonuclari (role=tool)."""
    cikti: list[dict[str, Any]] = [{"role": "system", "content": sistem}] if sistem else []
    for ms in mesajlar:
        icerik = ms.get("content")
        if isinstance(icerik, str):
            cikti.append({"role": ms["role"], "content": icerik})
        elif ms["role"] == "assistant":
            metin = "".join(b.get("text", "") for b in icerik if b.get("type") == "text")
            cagrilar = [
                {"id": b["id"], "type": "function", "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False)}}
                for b in icerik if b.get("type") == "tool_use"
            ]  # fmt: skip
            satir: dict[str, Any] = {"role": "assistant", "content": metin or None}
            if cagrilar:
                satir["tool_calls"] = cagrilar
            cikti.append(satir)
        else:
            for b in icerik:
                if b.get("type") == "tool_result":
                    cikti.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": str(b.get("content", ""))})
                elif b.get("type") == "text":
                    cikti.append({"role": "user", "content": b.get("text", "")})
    return cikti


def araclari_cevir(araclar: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"type": "function", "function": {"name": a["name"], "description": a["description"], "parameters": a["input_schema"]}} for a in araclar]


def yaniti_cevir(r: dict[str, Any]) -> dict[str, Any]:
    """OpenAI yaniti -> dahili bicim: {content: [text | tool_use bloklari], stop_reason, usage {input_tokens, output_tokens}, model}."""
    secim = (r.get("choices") or [{}])[0]
    ms = secim.get("message") or {}
    bloklar: list[dict[str, Any]] = []
    if (ms.get("content") or "").strip():
        bloklar.append({"type": "text", "text": ms["content"]})
    for i, c in enumerate(ms.get("tool_calls") or []):
        f = c.get("function") or {}
        ham = f.get("arguments")
        try:
            girdi = ham if isinstance(ham, dict) else json.loads(ham or "{}")
        except ValueError:
            girdi = {}  # bozuk arguman: arac hata doner, model duzeltir
        bloklar.append({"type": "tool_use", "id": c.get("id") or f"cagri_{i}", "name": f.get("name", ""), "input": girdi if isinstance(girdi, dict) else {}})
    kullanim = r.get("usage") or {}
    return {
        "content": bloklar, "model": r.get("model") or "",
        "stop_reason": "tool_use" if any(b["type"] == "tool_use" for b in bloklar) else "max_tokens" if secim.get("finish_reason") == "length" else "end_turn",
        "usage": {"input_tokens": int(kullanim.get("prompt_tokens") or 0), "output_tokens": int(kullanim.get("completion_tokens") or 0)},
    }  # fmt: skip


# --- ag --------------------------------------------------------------------------------------------------------------------------
def _baglam() -> ssl.SSLContext:
    ca = _ortam("TAMLIFE_YZ_YEREL_CA")
    return ssl.create_default_context(cafile=ca) if ca else ssl.create_default_context()


def _gonder(url: str, basliklar: dict[str, str], govde: bytes, zaman_asimi: float) -> dict[str, Any]:
    """Tek HTTP istegi (testlerde degistirilir). Basarisizlikta urllib hatalarini yukseltir."""
    istek = urllib.request.Request(url, data=govde, method="POST", headers=basliklar)
    with urllib.request.urlopen(istek, timeout=zaman_asimi, context=_baglam()) as yanit:
        return json.loads(yanit.read().decode("utf-8"))


def mesaj(
    *, mesajlar: list[dict[str, Any]], sistem: str = "", araclar: list[dict[str, Any]] | None = None, max_tokens: int = 4000,
    zaman_asimi: float | None = None, model: str | None = None, iptal: Callable[[], bool] | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Bir model turu. Donus: dahili bicimde yanit (content bloklari, stop_reason, usage). Hazir degilse 503; sunucuya ulasilamazsa 502.
    zaman_asimi: cagiranin verdigi sure AYNEN kullanilir (senkron cagirilar yavas modelde istegi dakikalarca bloklamasin); verilmezse TAMLIFE_YZ_YEREL_SURE.
    iptal: True donerse istek (ya da yeniden deneme) hic gonderilmez, 409 yukselir. Iptal edilen isin yardimci is parcacigi baglanti koptugunda 2 sn sonra istegi
    YENIDEN denerdi; o sirada uygulama baska bir is icin yeniden basladiysa dakikalarca hesaplama harcayan hayalet bir istek olurdu (gercek olcumde yakalandi)."""
    from app.yz import (
        yerel_sunucu,  # dairesel ice aktarmayi onler (yerel_sunucu bu modulu kullanir)
    )

    d = hazir_olmali()
    govde: dict[str, Any] = {
        "model": model or d["model"], "messages": mesajlari_cevir(sistem, mesajlar), "max_tokens": max_tokens, "temperature": SICAKLIK, "stream": False,
    }  # fmt: skip
    if _ortam("TAMLIFE_YZ_YEREL_DUSUNME") != "1":
        govde["chat_template_kwargs"] = {"enable_thinking": False}  # llama.cpp / vLLM: sablon destekliyorsa gizli akil yurutme kapanir, desteklemiyorsa yok sayilir
    if araclar:
        govde["tools"] = araclari_cevir(araclar)
    basliklar = {"content-type": "application/json"}
    if _ortam("TAMLIFE_YZ_YEREL_ANAHTAR"):
        basliklar["authorization"] = f"Bearer {_ortam('TAMLIFE_YZ_YEREL_ANAHTAR')}"
    ham = json.dumps(govde, ensure_ascii=False).encode("utf-8")
    sure = zaman_asimi if zaman_asimi is not None else _sayi("TAMLIFE_YZ_YEREL_SURE", VARSAYILAN_TUR_SURESI)
    son: Exception | None = None
    for deneme in range(2):
        if iptal is not None and iptal():
            raise UygulamaHatasi(409, m("İstek iptal edildi.", "The request was cancelled."))
        if yerel_sunucu.yonetiliyor():  # panel yonetiyorsa bosta kapanmis uygulamayi baslatir (yonetilmiyorsa hicbir sey yapmaz); her istegin ortak yolu: yorum, ajan, senkron cagrilar
            # model yukleme beklemesi cagiranin verdigi sureyi (en az 30 sn) asmaz: senkron cagri 'dakikalarca bloklamasin'; sure verilmediyse TAMLIFE_YZ_BASLATMA_SN
            yerel_sunucu.hazirla(bekle=max(30.0, sure) if zaman_asimi is not None else None, iptal=iptal)  # (onbellek isabetinde mesaj hic cagrilmaz: model bosuna baslatilmaz)
            if iptal is not None and iptal():
                raise UygulamaHatasi(409, m("İstek iptal edildi.", "The request was cancelled."))
        try:
            with yerel_sunucu.kullanimda():  # istek suresince uygulama bosta sayilip kapatilmaz
                yanit = yaniti_cevir(_gonder(adres() + "/chat/completions", basliklar, ham, sure))
            yanit["model"] = model or d["model"]  # llama-server modeli DOSYA YOLU olarak yankilar (E:\...gguf): sunucu yolu istemciye gitmez, ayarlanan ad doner
            return yanit
        except urllib.error.HTTPError as e:
            son = e
            if e.code not in YENIDEN_DENEME:
                break
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
            son = e
            if isinstance(e, TimeoutError | ValueError):
                break  # zaman asimi: ayni istegi tekrarlamak sureyi ikiye katlar
        if deneme == 0:
            time.sleep(2.0)
    kod = getattr(son, "code", None)
    if kod == 404:
        ipucu = m(" (model yüklü mü? TAMLIFE_YZ_YEREL_MODEL adını kontrol edin)", " (is the model loaded? check TAMLIFE_YZ_YEREL_MODEL)")
    elif isinstance(son, TimeoutError):
        ipucu = m(" (zaman aşımı: model yavaş; daha küçük model seçin ya da süre ayarlarını artırın: TAMLIFE_YZ_YEREL_SURE / TAMLIFE_YZ_AJAN_SURE)",
                  " (timeout: the model is slow; use a smaller model or raise the time settings: TAMLIFE_YZ_YEREL_SURE / TAMLIFE_YZ_AJAN_SURE)")
    else:
        ipucu = m(" (uygulama çalışıyor mu?)", " (is the application running?)")
    raise UygulamaHatasi(502, m("Yerel YZ servisine ulaşılamadı", "Could not reach the local AI service") + ipucu) from None

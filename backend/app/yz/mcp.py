# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""Panel araclarini MCP (Model Context Protocol) sunucusu olarak acar: SAKA'daki Claude Code / baska MCP istemcileri panel verisini AYNI
salt okunur araclarla (araclar.py) sorgulayabilir. stdio tasimasi, JSON-RPC 2.0, satir basina bir mesaj; yeni bagimlilik yok.

Kayit (Claude Code):  claude mcp add tamlife -- E:\\TAMLIFE\\.venv\\Scripts\\python.exe -m app.yz.mcp     (calisma dizini: E:\\TAMLIFE\\backend)
Ayarlar (ortam): TAMLIFE_MCP_KULLANICI (varsayilan admin; gorunurluk bu kullaniciya gore), TAMLIFE_YZ_VERI_MODU (varsayilan takma: musteri / CI /
kisi adlari kodlanir; kodlar oturum boyunca tutarlidir). Panel veritabani backend/.env'den okunur. stdout YALNIZ protokol icindir; gunluk stderr'e gider.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

from app.session import Principal
from app.yz import araclar, saglayici
from app.yz.takma import Takma

PROTOKOL = "2025-06-18"
SUNUCU = {"name": "tamlife", "version": "1.0.0"}


class Sunucu:
    """Oturum boyunca tek takma ad defteri: ayni musteri ayni kodu tasir; model onceki cagridaki kodu sonrakinde kullanabilir."""

    def __init__(self, kullanici: str = "admin", mod: str | None = None) -> None:
        self.user = Principal(username=kullanici, role="admin", is_admin=True)
        self.mod = mod or saglayici.veri_modu()
        self.takma: Takma | None = None

    def _baglam(self, db: Any) -> araclar.Baglam:
        if self.takma is None:
            self.takma = araclar.baglam_olustur(db, self.user, self.mod).takma
        return araclar.Baglam(db=db, user=self.user, takma=self.takma)

    def arac_cagir(self, ad: str, girdi: object) -> dict[str, Any]:
        from app.db import oturum

        with oturum() as db:
            return araclar.calistir(self._baglam(db), ad, girdi)

    def isle(self, mesaj: dict[str, Any]) -> dict[str, Any] | None:
        """Bir JSON-RPC mesaji -> yanit (bildirimlerde None)."""
        yontem, kimlik = mesaj.get("method"), mesaj.get("id")

        def sonuc(r: dict[str, Any]) -> dict[str, Any]:
            return {"jsonrpc": "2.0", "id": kimlik, "result": r}

        def hata(kod: int, metin: str) -> dict[str, Any]:
            return {"jsonrpc": "2.0", "id": kimlik, "error": {"code": kod, "message": metin}}

        if kimlik is None:  # bildirim (notifications/initialized ...): yanit verilmez
            return None
        if yontem == "initialize":
            istenen = (mesaj.get("params") or {}).get("protocolVersion")
            return sonuc({"protocolVersion": istenen or PROTOKOL, "capabilities": {"tools": {}}, "serverInfo": SUNUCU})
        if yontem == "ping":
            return sonuc({})
        if yontem == "tools/list":
            return sonuc({"tools": [{"name": s["name"], "description": s["description"], "inputSchema": s["input_schema"]} for s in araclar.semalar()]})
        if yontem == "tools/call":
            p = mesaj.get("params") or {}
            if p.get("name") not in araclar.ARACLAR:
                return hata(-32602, f"Bilinmeyen araç: {str(p.get('name'))[:40]}")
            r = self.arac_cagir(p["name"], p.get("arguments"))
            return sonuc({"content": [{"type": "text", "text": json.dumps(r, ensure_ascii=False, default=str)}], "isError": "hata" in r})
        return hata(-32601, "Yöntem desteklenmiyor.")


def main() -> None:  # pragma: no cover - stdio dongusu; Sunucu.isle testlerde dogrudan
    from app.config import env_dosyasi_yukle

    env_dosyasi_yukle()
    s = Sunucu(os.environ.get("TAMLIFE_MCP_KULLANICI", "admin"))
    for satir in sys.stdin:
        satir = satir.strip()
        if not satir:
            continue
        try:
            yanit = s.isle(json.loads(satir))
        except json.JSONDecodeError:
            yanit = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Geçersiz JSON."}}
        except Exception:  # noqa: BLE001 - sunucu bir cagri yuzunden dusmez; ayrinti stderr'e, istemciye sade hata
            print("mcp hatasi", file=sys.stderr)
            yanit = {"jsonrpc": "2.0", "id": None, "error": {"code": -32603, "message": "İç hata."}}
        if yanit is not None:
            sys.stdout.write(json.dumps(yanit, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()

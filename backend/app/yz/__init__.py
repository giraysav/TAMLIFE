# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAM paneli - izinsiz kopyalanamaz, dagitilamaz.
"""TAM analiz ajani (2026-11-29): panel verisini SALT OKUNUR araclarla kendisi sorgulayan, adim adim dusunen, derin analiz ve oneri uretan
YZ ajani. Parcalar:
  saglayici : SAKA agi gecidi (Anthropic Messages API, arac cagirma) istemcisi; anahtar yalniz ortam degiskeninde
  takma     : modele giden veride musteri / CI / kisi adlarini kodlar (Musteri-07), yanitta yerelde geri koyar; IP, e-posta, telefon temizlenir
  araclar   : salt okunur arac kayit defteri (tek kaynak; ajan dongusu ve MCP sunucusu ayni araclari kullanir)
  ajan      : arac cagirma dongusu (adim / sure / arac sinirli), iz (hangi arac ne sordu) ve kullanim
  isler     : arka plan isleri (ilerleme canli izlenir), kullanici basina tek is, gecmis veritabaninda
  api       : /api/v1/yz ; mcp : ayni araclar MCP sunucusu olarak (python -m app.yz.mcp)
Mevcut tek seferlik YZ cagrilari (app.onedesk.yz: SLA ozeti, Radar, RCA) ayri kalir; sonra bu cekirdege baglanir.
"""

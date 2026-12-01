# TAMLIFE – çalışma kuralları

<!-- Copyright (c) 2026 Giray Sav. Tüm hakları saklıdır. TAMLIFE paneli - izinsiz kopyalanamaz, dağıtılamaz. -->

Kod sahibi: Giray Sav (Technical Account Manager; Fullstack Designer). Yeni dosyalara telif satırı eklenir.
Görünen telif (iki ortalı satır): `© TAMLife 2026 · Giray Sav` / `TEAM-TAM at Turkcell Superonline · Tüm hakları saklıdır.` — "TAMLife 2026" ekip posta kutusuna (mailto), "Turkcell Superonline" kurumsal sayfaya bağlıdır; "TEAM-TAM" üzerine gelince proje ekibi açılır. Panel tasarımı tamamen yapay zekâ ile, [Turkcell SAKA](https://saka.turkcell.com.tr) platformu kullanılarak geliştirilmiştir; proje ekibi [NOTICE](NOTICE) içindedir.
Ayrıntılı mimari, kurulum ve test komutları: [README.md](README.md).

## Dil ve kimlik
- Tüm yanıtlar, mesajlar ve arayüz metinleri **Türkçe**.
- Sunucu işleri `TURKCELL\TAMLIFEADLOG` kimliğiyle yapılır. Oracle (ReportDB) giriş tetikleyicisi SYSTEM / makine hesabını
  reddeder (ORA-04088): Oracle'a bağlanan her işçi TAMLIFEADLOG servis kopyasından başlatılır, panel sürecinden değil.
- Geliştirme canlı sunucuda yapılır.

## Veri kuralları
- Alarm: ReportDB · şikayet/talep: OneDesk · envanter (CMDB): ONENT · devre trafiği: MSSQL LOE. Eşleşme Müşteri No + CI adı.
- Kullanıcı ekranlarında kaynak adı (ReportDB / OneDesk / ONENT / TEMIP) ve ham DB hatası **gösterilmez**.
- Envanterden IP, SNMP, e-posta, VAN/LAN ve kullanıcı adı **alınmaz ve gösterilmez**. MSSQL `tempcilist`ten yalnız CINAME ve RRD_ID okunur.
  Kaynağa `SELECT *` atılmaz; yalnız gereken sütunlar seçilir.
- YZ yerel çalışır (`app/yz`: llama.cpp vb., dış API ve anahtar yok); ajan salt okunurdur, yazan araç eklenmez; adres başka makineyse adlar kodlanır, IP / e-posta / telefon her modda kodlanır.
- YZ analizi iki katmanlıdır (bu sunucuda GPU ve AVX yok, 8 vCPU: 4B model ~2 token/sn): **kural tabanlı bulgu motoru** (`bulgu.py`) raporu anında ve modelsiz üretir; **model yorumu** yalnız kullanıcı isteyince eklenir
  (3-4 dk, 6 çekirdek; `TAMLIFE_YZ_YORUM`; Kayıt Takibi RCA yorumu da aynı kuyruktaki arka plan işidir). Araç çağıran model ajanı (`TAMLIFE_YZ_AJAN_MODU=ajan`) hızlı donanıma kalır. Model uygulamasını panel gerektiğinde başlatır, boşta durdurur (`yerel_sunucu.py`).
- Otomatik gelen veri için elle aktarma yolu, ölü kod, bayat parti bırakılmaz; bir alanı iki yer yazmaz.

## Arayüz (ekran-react)
- Canlı paket `ekran-react/dist` kaynaktan (`src`) ileride (18 Kasım sonrası yamalar). Kaynaktan derleme dist'i ezmemeli.
- dist JS yamasında yalnız derlenmiş CSS'te olan Tailwind sınıfları; yoksa satır içi style. Yamadan önce yedek, sonra `node --check`.
- `dist/rapor-trafik.js` gibi yardımcı betikler değişince `dist-demo/` ve `public/` kopyaları da güncellenir.
- Telif satırı ve proje ekibi kartı `public/telif.js` ile çizilir (arayüzde ekip bilgisi yalnız orada; NOTICE ve README'deki liste belge kopyasıdır, ekip değişince üçü birlikte güncellenir — `tests/test_arayuz_kopyalar.py` denetler; `[data-tl-telif]` işaretli iki yer: giriş notu, yan menü alt bilgisi). El yazısı betikler ve stil (`telif.js`, `yz-analiz.js`, `rapor-trafik.js`, `duzen.css`) `public/`, `dist/`, `dist-demo/` altında birebir aynı kalır (aynı test).
  Bu öğeler büyük harf kuralından `data-harf-koru` ile muaftır (marka yazımı, e-posta ve Türkçe harfli adlar yazıldığı gibi görünür).

## Test, commit, yayın
- `cd backend; ..\.venv\Scripts\python -m pytest` (247) ve ayrı komutla `pytest tests_v35` (734 geçer, 110 gerekçeli atlanır).
- **Canlı sunucuda ağır iş yapma (ya da `Idle` öncelikle yap):** panel süreci `BelowNormal` çalışır; test paketi, model denemesi, tarayıcı otomasyonu, canlı veritabanında toplu tarama ya da çok ajanlı inceleme
  normal öncelikle koşarsa paneli aç bırakır ve erişilemez yapar (2026-12-01 yaşandı). Ağır işi `Start-Process` ile başlatıp `$p.PriorityClass = 'Idle'` yap; alt ajanlara kod çalıştırtma.
  İstisna: gecikme ölçen `tests_v35/test_yuk_async_bellek.py` Idle'da CPU'dan mahrum kalıp yanlış düşer; onu `BelowNormal` ile tek başına koş.
- Paneli yeniden başlatmadan önce commit edilir.
- Push yalnız kullanıcı isteyince, tek dal, etkileşimsiz; `.env`, veritabanı ve sırlar asla gönderilmez; `--all` / `--mirror` / force yok.

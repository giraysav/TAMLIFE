/*! TAMLIFE (c) 2026 Giray Sav - Tum haklari saklidir. Izinsiz kopyalanamaz, dagitilamaz. */
/* Utilizasyon > Excel Modeli / Kapasite Modeli (DEMO, 2026-11-28 kullanici): iki ayri deneme ekrani. HICBIR SEY KAYDEDILMEZ.
   - "Kapasite Modeli": canli panel verisiyle musteri basina aylik efor saati, TAM basina kapasite ve doluluk, en az tasimali dengeleme onerisi.
     Parametreler gorunur ve denenir (yalniz bu istek icin). Uc: GET /api/v1/skor/model
   - "Excel Modeli": kullanicinin Excel atama dosyasi (Musteri Adi / Atanan TAM / 3 puan sutunu) bellekte okunur; denge analizi ve panelle
     karsilastirma. Uc: PUT /api/v1/skor/model/excel (ham .xlsx govdesi)
   React'tan bagimsiz; utilizasyon sayfasi window.TamlifeUtilModel.kur(el, {dil, tur: "model" | "excel"}) ile baglar. */
(function () {
  "use strict";
  var C = { navy: "#002855", metin: "#0f172a", ikincil: "#475569", soluk: "#94a3b8", cizgi: "#e2e8f0", zemin: "#f8fafc", yesil: "#047857",
    yesilZ: "#ecfdf5", amber: "#b45309", amberZ: "#fffbeb", kirmizi: "#b91c1c", kirmiziZ: "#fef2f2", mavi: "#1d4ed8", maviZ: "#eff6ff", sari: "#ffc72c" };
  var M = {
    tr: {
      modelBaslik: "Kapasite Modeli", modelDemo: "ÖNERİ · DEMO",
      modelAciklama: "Her müşterinin aylık efor saati ile her TAM'ın kullanılabilir saati karşılaştırılır; doluluk = yük ÷ kapasite. Dengeleme, en az müşteri taşıyarak tüm TAM'ları ekip ortalamasının ±bandına çeker. Hiçbir şey kaydedilmez: skor, atama ve ayarlar değişmez.",
      uyari: "Varsayılan saatler henüz ölçülmüş değildir (planlama varsayımı). TAM'ların 2–4 haftalık zaman kaydıyla ayarlanana kadar sonuç yön gösterir, kesin yük değildir. Segment, uzmanlık ve süreklilik kısıtları modele henüz eklenmedi.",
      yukleniyor: "Hesaplanıyor…", yuklenemedi: "Model hesaplanamadı.", tekrar: "Tekrar dene",
      kpiTam: "TAM", kpiMusteri: "Müşteri", kpiDoluluk: "Ekip doluluğu", kpiDenge: "Denge (değişim katsayısı)", kpiBant: "Bandın içindeki TAM",
      kpiMusteriAlt: function (a, s) { return a ? a + " atanmamış" : "tümü atanmış"; },
      kpiDolulukAlt: function (y, k) { return Math.round(y) + " saat yük · " + Math.round(k) + " saat kapasite"; },
      tamTablo: "TAM doluluğu", tam: "TAM", musteri: "Müşteri", yuk: "Yük (saat)", kapasite: "Kapasite (saat)", doluluk: "Doluluk", ekibe: "Ekibe göre", durum: "Durum",
      kademe: "Kademe (Y/O/S)", mevcut: "Mevcut ağırlık", hedefCizgi: "hedef", gun: function (c, i) { return c + "/" + i + " gün"; },
      asiri: "Aşırı", yuksek: "Yüksek", dengeli: "Dengeli", dusuk: "Boş kapasite",
      dengeBaslik: "Dengeleme önerisi (en az taşıma)", simdi: "Şimdi", oneriSonrasi: "Öneri sonrası", sifirdan: "Sıfırdan dağıtım (kuramsal)",
      cv: "değişim katsayısı", oran: "en dolu / en boş", bantta: function (n, t) { return n + "/" + t + " TAM bantta"; },
      tasinir: function (n) { return n + " müşteri el değiştirir"; }, tasinirSifir: function (n) { return n + " müşteri el değiştirirdi (uygulanamaz)"; },
      oneriYok: "Dağılım zaten bantta; taşıma önerisi yok.", oneriNot: "Her öneri sırayla uygulanır; satırdaki doluluklar o adımdan sonraki değerdir.",
      tur: "İşlem", tasi: "Taşı", takas: "Takas", saat: "Saat", kimden: "Kimden", kime: "Kime", sonra: "Sonra",
      enYuksek: "En yüksek eforlu müşteriler", ad: "Müşteri", segment: "Segment", skor: "Skor", kademeK: "Kademe", taban: "Taban", insan: "Şikayet/talep", alarm: "Alarm", karma: "Karmaşıklık", rapor: "Rapor", toplam: "Toplam saat",
      parametreler: "Parametreler (denenebilir, kaydedilmez)", hesapla: "Yeniden hesapla", varsayilan: "Varsayılana dön",
      nasil: "Nasıl hesaplanır?",
      nasilMetin: "Müşteri eforu (saat/ay) = kademe tabanı (final skordan: yüksek / orta / standart) + şikayet ve talep (TAM payı kadar) + alarm (tavanlı) + lokasyon ve servis karmaşıklığı + aylık rapor. TAM kapasitesi = bu ayın çalışılabilir günü (izin ve tatil düşülür) × günlük saat × (1 − idari pay). Doluluk = yük ÷ kapasite; hedef %80 civarıdır, çünkü doluluk bunun üstüne çıktıkça bekleme hızla artar. Denge bandı: her TAM'ın doluluğu ekip ortalamasının ±%10'u içinde olmalı.",
      grKapasite: "Kapasite", grEfor: "Müşteri eforu", grDenge: "Dengeleme",
      excelBaslik: "Excel Modeli", excelDemo: "YÜKLENEN DOSYA · DEMO",
      excelAciklama: "TAM–müşteri atama Excel'i (Müşteri Adı, Atanan TAM, Altyapı / Operasyonel / Stratejik puanları) bellekte okunur; her TAM'ın portföy yükü, dağılımın dengesi ve panelle karşılaştırması hesaplanır. Dosya ve sonuç kaydedilmez.",
      dosyaSec: "Excel dosyası seç (.xlsx)", dosyaDegistir: "Başka dosya seç", okunuyor: "Okunuyor…", dosyaYok: "Henüz dosya seçilmedi. Atama Excel'ini seçtiğinizde analiz burada görünür.",
      agirliklar: "Puan ağırlıkları", altyapi: "Altyapı", operasyonel: "Operasyonel", stratejik: "Stratejik",
      eKpiMusteri: "Müşteri", eKpiTam: "TAM", eKpiDenge: "Portföy yükü dengesi", eKpiAdet: "Müşteri adedi dengesi", eKpiPuan: "Ortalama puan",
      eKpiPuanAlt: function (n) { return n + " farklı puan değeri"; }, eKpiBant: function (n, t) { return n + "/" + t + " TAM bantta"; },
      eTablo: "TAM portföy yükü", eYuk: "Portföy yükü (puan)", eOrt: "Ort. puan", eYuksek: "Yüksek (≥8)", eSegment: "Segmentler", ePanelDol: "Panel modeli doluluğu", ePanelMus: "Panel müşterisi",
      karsilastirma: "Panelle karşılaştırma", kEslesen: "Ad eşleşmesi", kAyni: "Eşleşenlerde aynı TAM", kPuanSkor: "Excel puanı ↔ panel skoru", kPuanEfor: "Excel puanı ↔ model eforu", kTamYuk: "TAM yük sırası ↔ model doluluğu",
      kNot: "Excel'de Müşteri No yok; eşleşme müşteri adından yapıldı, bu yüzden oranlar yaklaşıktır. Korelasyon: 1 = aynı sıralama, 0 = ilişkisiz (sıra korelasyonu).",
      kModelDenge: "Kapasite modeline göre (aynı atama)", kExcelDenge: "Denge — Excel puanına göre",
      dagilim: "Boyut puanı dağılımı", atlanan: function (n) { return n + " satır eksik bilgi nedeniyle atlandı."; },
      kaydedilmez: "Dosya yalnız bu ekranda okunur; panele kaydedilmez, atamalar değişmez.", yetersiz: "—"
    },
    en: {
      modelBaslik: "Capacity model", modelDemo: "PROPOSAL · DEMO",
      modelAciklama: "Each customer's monthly effort hours are compared with each TAM's available hours; utilization = load ÷ capacity. Balancing moves as few customers as possible to bring every TAM within ± a band of the team average. Nothing is saved: scores, assignments and settings stay unchanged.",
      uyari: "The default hours have not been measured yet (planning assumptions). Until calibrated with 2–4 weeks of TAM time tracking the result shows direction, not exact load. Segment, expertise and continuity constraints are not in the model yet.",
      yukleniyor: "Calculating…", yuklenemedi: "The model could not be calculated.", tekrar: "Retry",
      kpiTam: "TAMs", kpiMusteri: "Customers", kpiDoluluk: "Team utilization", kpiDenge: "Balance (coefficient of variation)", kpiBant: "TAMs within band",
      kpiMusteriAlt: function (a) { return a ? a + " unassigned" : "all assigned"; },
      kpiDolulukAlt: function (y, k) { return Math.round(y) + " h load · " + Math.round(k) + " h capacity"; },
      tamTablo: "TAM utilization", tam: "TAM", musteri: "Customers", yuk: "Load (h)", kapasite: "Capacity (h)", doluluk: "Utilization", ekibe: "vs team", durum: "Status",
      kademe: "Tier (H/M/S)", mevcut: "Current weight", hedefCizgi: "target", gun: function (c, i) { return c + "/" + i + " days"; },
      asiri: "Overloaded", yuksek: "High", dengeli: "Balanced", dusuk: "Spare capacity",
      dengeBaslik: "Balancing proposal (fewest moves)", simdi: "Now", oneriSonrasi: "After proposal", sifirdan: "From scratch (theoretical)",
      cv: "coefficient of variation", oran: "busiest / quietest", bantta: function (n, t) { return n + "/" + t + " TAMs in band"; },
      tasinir: function (n) { return n + " customers change hands"; }, tasinirSifir: function (n) { return n + " customers would change hands (not practical)"; },
      oneriYok: "Distribution is already within the band; no moves proposed.", oneriNot: "Proposals apply in order; utilization shown is the value after that step.",
      tur: "Action", tasi: "Move", takas: "Swap", saat: "Hours", kimden: "From", kime: "To", sonra: "After",
      enYuksek: "Highest-effort customers", ad: "Customer", segment: "Segment", skor: "Score", kademeK: "Tier", taban: "Base", insan: "Complaints/requests", alarm: "Alarms", karma: "Complexity", rapor: "Report", toplam: "Total hours",
      parametreler: "Parameters (adjustable, not saved)", hesapla: "Recalculate", varsayilan: "Reset to defaults",
      nasil: "How is it calculated?",
      nasilMetin: "Customer effort (h/month) = tier base (from the final score: high / medium / standard) + complaints and requests (the share needing a TAM) + alarms (capped) + location and service complexity + monthly report. TAM capacity = this month's workable days (leave and holidays removed) × hours per day × (1 − admin share). Utilization = load ÷ capacity; the target is about 80% because waiting grows quickly above it. Balance band: every TAM's utilization within ±10% of the team average.",
      grKapasite: "Capacity", grEfor: "Customer effort", grDenge: "Balancing",
      excelBaslik: "Excel model", excelDemo: "UPLOADED FILE · DEMO",
      excelAciklama: "The TAM–customer assignment Excel (customer name, assigned TAM, infrastructure / operational / strategic scores) is read in memory; each TAM's portfolio load, the balance of the distribution and a comparison with the panel are calculated. Neither the file nor the result is saved.",
      dosyaSec: "Choose Excel file (.xlsx)", dosyaDegistir: "Choose another file", okunuyor: "Reading…", dosyaYok: "No file chosen yet. Choose the assignment Excel and the analysis appears here.",
      agirliklar: "Score weights", altyapi: "Infrastructure", operasyonel: "Operational", stratejik: "Strategic",
      eKpiMusteri: "Customers", eKpiTam: "TAMs", eKpiDenge: "Portfolio load balance", eKpiAdet: "Customer count balance", eKpiPuan: "Average score",
      eKpiPuanAlt: function (n) { return n + " distinct score values"; }, eKpiBant: function (n, t) { return n + "/" + t + " TAMs in band"; },
      eTablo: "TAM portfolio load", eYuk: "Portfolio load (pts)", eOrt: "Avg score", eYuksek: "High (≥8)", eSegment: "Segments", ePanelDol: "Panel model utilization", ePanelMus: "Panel customers",
      karsilastirma: "Comparison with the panel", kEslesen: "Name match", kAyni: "Same TAM among matches", kPuanSkor: "Excel score ↔ panel score", kPuanEfor: "Excel score ↔ model effort", kTamYuk: "TAM load order ↔ model utilization",
      kNot: "The Excel has no customer number; matching is by customer name, so the rates are approximate. Correlation: 1 = same ranking, 0 = unrelated (rank correlation).",
      kModelDenge: "by the capacity model (same assignment)", kExcelDenge: "Balance — by the Excel scores",
      dagilim: "Dimension score distribution", atlanan: function (n) { return n + " rows skipped for missing data."; },
      kaydedilmez: "The file is read only on this screen; nothing is saved and assignments stay unchanged.", yetersiz: "—"
    }
  };
  Object.assign(M.tr, {
    modelAciklama: "Her müşterinin aylık efor saati ile her TAM'ın kullanılabilir saati karşılaştırılır; doluluk = yük ÷ kapasite. TAM'lar 8 saat çalışır ama SPOC olarak mesai dışında (17:00 sonrası, hafta sonu) her an aranabilir ve eskalasyon yapılabilir. Mesai dışı yük, kayıtların gerçek açılış saatlerinden ve bir eskalasyon kural setinden hesaplanır. Müşteri kritikliği ve sektör iletişim yükünü artırır. Dengeleme, en az müşteri taşıyarak tüm TAM'ları ekip ortalamasının ±bandına çeker. Hiçbir şey kaydedilmez: skor, atama ve ayarlar değişmez.",
    spocBaslik: "7/24 SPOC: mesai dışı eskalasyon kural seti",
    spocMetin: function (p) { return "TAM'lar " + p.gunluk_saat + " saat çalışır (" + p.mesai_bas + ":00–" + p.mesai_bit + ":00) ama SPOC olarak her an aranabilir ve eskalasyon yapılabilir. Her kayıt açıldığı saate göre mesai içi / akşam / hafta sonu sayılır. Mesai içi kayıtlar normal efora girer; mesai dışı kayıtlar aşağıdaki kural setiyle TAM'ın beklenen aranma / eskalasyon yüküne çevrilir. Mesai dışı saat yükte " + p.mesai_disi_carpan + " kat, hafta sonu eskalasyonu ayrıca " + p.hafta_sonu_carpan + " kat sayılır."; },
    kpiEsk: "Beklenen eskalasyon", kpiEskAlt: function (a, s) { return "ayda " + Math.round(a) + " arama / eskalasyon · " + Math.round(s) + " saat"; },
    kpiMesaiDisi: "Mesai dışı pay", kpiMesaiDisiAlt: function (s, t) { return Math.round(s) + " / " + Math.round(t) + " saat yük mesai dışında"; },
    mesaiDisi: "Mesai dışı (saat/ay · hafta)", eskAdet: "Eskalasyon (adet/ay)", kritikM: "Kritik / yüksek", kritiklik: "Kritiklik", sektor: "Sektör", fatura: "Fatura", carpan: "Çarpan", esk: "Eskalasyon",
    mesaiDisiOran: "Mesai dışı %", yukK: "Yük (saat)", tumMusteriler: "Tüm müşteriler", ara: "Müşteri / TAM / sektör ara…", gosterilen: function (n, t) { return n + " / " + t + " müşteri"; },
    kuralBaslik: "Eskalasyon kural seti (ekip toplamı)", kural: "Kural", kosul: "Koşul", sure: "Süre", mesaiDisiKayit: "Mesai dışı kayıt (adet/ay)", beklenen: "Beklenen eskalasyon (adet/ay)", saatAy: "Saat/ay",
    kuralAd: { sikayet: "Mesai dışı şikayet", talep: "Mesai dışı talep", alarm: "Mesai dışı alarm", cagri: "Doğrudan arama / eskalasyon beklentisi" },
    kuralKosul: function (k, p) {
      var y = function (v) { return "%" + sayiMetni(v * 100, "tr", 2); };
      if (k.kural === "sikayet" || k.kural === "talep") return "Her kaydın " + y(k.olasilik) + "'i TAM'a eskale olur";
      if (k.kural === "alarm") return "Kritikliğe göre: kritik " + y(k.olasilik.kritik) + " · yüksek " + y(k.olasilik.yuksek) + " · orta " + y(k.olasilik.orta) + " · standart " + y(k.olasilik.standart) + " (tavanlı)";
      var n = function (v) { return sayiMetni(v, "tr", 2); };
      return "Kritikliğe göre müşteri başına ayda: kritik " + n(k.olasilik.kritik) + " · yüksek " + n(k.olasilik.yuksek) + " · orta " + n(k.olasilik.orta) + " · standart " + n(k.olasilik.standart) + " arama";
    },
    kuralNot: function (p) { return "Hafta sonu kayıtları ×" + p.hafta_sonu_carpan + " ağırlanır; sektör duyarlılığı eskalasyon saatini çarpar, kritiklik olasılığı belirler. Resmi tatil olan hafta içi günler mesai içi sayılır."; },
    kapsamBaslik: "Veri kapsamı",
    kapsamMetin: function (k) { return "Fatura verisi: " + k.fatura + "/" + k.musteri + " müşteri · Sektör girilmemiş: " + k.sektor_bos + " · Kritik CI işaretli: " + k.kritik_ci + " · Erken uyarı sinyali olan: " + k.erken_uyari + " · Kayıt saati olan: " + k.kayit_saati; },
    kapsamUyari: function (k) { return "Fatura hacmi yalnız " + k.fatura + " müşteri için yüklü; diğerlerinde fatura etkisi 0 sayılıyor. Kritik CI işareti de çok az müşteride var (" + k.kritik_ci + "); kritiklik ağırlıklı olarak segmentten ve erken uyarıdan geliyor."; },
    kritikSeviye: { kritik: "Kritik", yuksek: "Yüksek", orta: "Orta", standart: "Standart" }, sektorSinifi: { yuksek: "Yüksek duyarlılık", orta: "Orta", standart: "Standart" },
    grEsk: "Mesai ve eskalasyon kural seti", grKritik: "İletişim kritikliği ve sektör", grFatura: "Fatura hacmi (aylık ek saat)",
    nasilMetin: "Müşteri eforu (saat/ay) = mesai içi iletişim yükü [kademe tabanı (final skordan) + mesai içi şikayet/talep (TAM payı kadar) + mesai içi alarm (tavanlı)] × (sektör × iletişim kritikliği çarpanı) + yapısal yük [fatura hacmi basamağı + lokasyon/servis karmaşıklığı + aylık rapor süresi × rapor birimi] + mesai dışı eskalasyon (kural seti). Kayıtların mesai içi / dışı oranı gerçek açılış saatlerinden gelir. Mesai dışı eskalasyon: şikayet ve talepte olasılık × süre, alarmda kritikliğe göre çok düşük olasılık × süre (tavanlı), ayrıca kritikliğe göre müşteri başına aylık arama beklentisi × süre; hafta sonu ek çarpanla, sektör çarpanıyla. Mesai dışı saat yükte çarpanla ağırlanır. İletişim kritikliği: segment SA/PA +1, kritik işaretli CI +1, erken uyarı kritik +2 / yüksek +1, fatura ≥ 4 milyon TL +1; 3+ kritik, 2 yüksek, 1 orta. TAM kapasitesi = bu ayın çalışılabilir günü (izin ve tatil düşülür) × günlük saat × (1 − idari pay). Doluluk = yük ÷ kapasite; hedef %80 civarıdır, çünkü doluluk bunun üstüne çıktıkça bekleme hızla artar. Denge bandı: her TAM'ın doluluğu ekip ortalamasının ±%10'u içinde olmalı."
  });
  Object.assign(M.en, {
    modelAciklama: "Each customer's monthly effort hours are compared with each TAM's available hours; utilization = load ÷ capacity. TAMs work 8 hours but, as SPOC, can be called and escalated to at any time outside hours (after 17:00, weekends). The out-of-hours load is calculated from the real opening times of records and an escalation rule set. Customer criticality and sector raise the communication load. Balancing moves as few customers as possible to bring every TAM within ± a band of the team average. Nothing is saved: scores, assignments and settings stay unchanged.",
    spocBaslik: "24/7 SPOC: out-of-hours escalation rule set",
    spocMetin: function (p) { return "TAMs work " + p.gunluk_saat + " hours (" + p.mesai_bas + ":00–" + p.mesai_bit + ":00) but, as SPOC, can be called and escalated to at any time. Each record counts as in-hours / evening / weekend by the time it was opened. In-hours records go into normal effort; out-of-hours records are turned into the TAM's expected call / escalation load by the rule set below. Out-of-hours time counts " + p.mesai_disi_carpan + "× in the load and weekend escalations a further " + p.hafta_sonu_carpan + "×."; },
    kpiEsk: "Expected escalations", kpiEskAlt: function (a, s) { return Math.round(a) + " calls / escalations per month · " + Math.round(s) + " h"; },
    kpiMesaiDisi: "Out-of-hours share", kpiMesaiDisiAlt: function (s, t) { return Math.round(s) + " / " + Math.round(t) + " h of load is out of hours"; },
    mesaiDisi: "Out of hours (h/month · week)", eskAdet: "Escalations (per month)", kritikM: "Critical / high", kritiklik: "Criticality", sektor: "Sector", fatura: "Invoice", carpan: "Factor", esk: "Escalation",
    mesaiDisiOran: "Out-of-hours %", yukK: "Load (h)", tumMusteriler: "All customers", ara: "Search customer / TAM / sector…", gosterilen: function (n, t) { return n + " / " + t + " customers"; },
    kuralBaslik: "Escalation rule set (team total)", kural: "Rule", kosul: "Condition", sure: "Duration", mesaiDisiKayit: "Out-of-hours records (per month)", beklenen: "Expected escalations (per month)", saatAy: "Hours/month",
    kuralAd: { sikayet: "Out-of-hours complaint", talep: "Out-of-hours request", alarm: "Out-of-hours alarm", cagri: "Direct call / escalation expectation" },
    kuralKosul: function (k, p) {
      var y = function (v) { return sayiMetni(v * 100, "en", 2) + "%"; };
      if (k.kural === "sikayet" || k.kural === "talep") return y(k.olasilik) + " of records escalate to the TAM";
      if (k.kural === "alarm") return "By criticality: critical " + y(k.olasilik.kritik) + " · high " + y(k.olasilik.yuksek) + " · medium " + y(k.olasilik.orta) + " · standard " + y(k.olasilik.standart) + " (capped)";
      var n = function (v) { return sayiMetni(v, "en", 2); };
      return "By criticality, per customer per month: critical " + n(k.olasilik.kritik) + " · high " + n(k.olasilik.yuksek) + " · medium " + n(k.olasilik.orta) + " · standard " + n(k.olasilik.standart) + " calls";
    },
    kuralNot: function (p) { return "Weekend records are weighted ×" + p.hafta_sonu_carpan + "; sector sensitivity multiplies the escalation hours and criticality sets the probability. Weekday public holidays count as in-hours."; },
    kapsamBaslik: "Data coverage",
    kapsamMetin: function (k) { return "Invoice data: " + k.fatura + "/" + k.musteri + " customers · Sector missing: " + k.sektor_bos + " · Critical CI flagged: " + k.kritik_ci + " · With early-warning signal: " + k.erken_uyari + " · With record times: " + k.kayit_saati; },
    kapsamUyari: function (k) { return "Invoice volume is loaded for only " + k.fatura + " customers; the invoice effect counts as 0 for the others. Critical-CI flags are also rare (" + k.kritik_ci + "); criticality mostly comes from segment and early warning."; },
    kritikSeviye: { kritik: "Critical", yuksek: "High", orta: "Medium", standart: "Standard" }, sektorSinifi: { yuksek: "High sensitivity", orta: "Medium", standart: "Standard" },
    grEsk: "Working hours and escalation rule set", grKritik: "Communication criticality and sector", grFatura: "Invoice volume (extra hours per month)",
    nasilMetin: "Customer effort (h/month) = in-hours communication load [tier base (from the final score) + in-hours complaints/requests (the share needing a TAM) + in-hours alarms (capped)] × (sector × communication-criticality factor) + structural load [invoice-volume step + location/service complexity + monthly report time × report units] + out-of-hours escalation (rule set). The in-hours / out-of-hours split comes from the real opening times of records. Out-of-hours escalation: for complaints and requests probability × duration, for alarms a very low criticality-based probability × duration (capped), plus an expected number of calls per customer per month by criticality × duration; with a weekend factor and the sector factor. Out-of-hours time is weighted in the load. Communication criticality: segment SA/PA +1, critical-flagged CI +1, early warning critical +2 / high +1, invoice ≥ 4 million TL +1; 3+ critical, 2 high, 1 medium. TAM capacity = this month's workable days (leave and holidays removed) × hours per day × (1 − admin share). Utilization = load ÷ capacity; the target is about 80% because waiting grows quickly above it. Balance band: every TAM's utilization within ±10% of the team average."
  });

  var DURUM_RENK = { asiri: [C.kirmizi, C.kirmiziZ], yuksek: [C.amber, C.amberZ], dengeli: [C.yesil, C.yesilZ], dusuk: [C.mavi, C.maviZ] };
  var PARAMETRELER = [
    { gr: "grKapasite", alan: [
      { k: "gunluk_saat", tr: "Günlük saat (mesai)", en: "Hours per day (working)", adim: 0.5 }, { k: "idari_pay", tr: "İdari pay (%)", en: "Admin share (%)", yuzde: true },
      { k: "hedef_doluluk", tr: "Hedef doluluk (%)", en: "Target utilization (%)", yuzde: true }, { k: "denge_bandi", tr: "Denge bandı ± (%)", en: "Balance band ± (%)", yuzde: true }] },
    { gr: "grEsk", alan: [
      { k: "mesai_bas", tr: "Mesai başlangıcı (saat)", en: "Working hours start (h)" }, { k: "mesai_bit", tr: "Mesai bitişi (saat)", en: "Working hours end (h)" },
      { k: "mesai_disi_carpan", tr: "Mesai dışı saat çarpanı", en: "Out-of-hours multiplier", adim: 0.1 }, { k: "hafta_sonu_carpan", tr: "Hafta sonu ek çarpanı", en: "Weekend extra multiplier", adim: 0.05 },
      { k: "esk_sikayet_olasilik", tr: "Şikayet eskalasyon olasılığı (%)", en: "Complaint escalation probability (%)", yuzde: true, adim: 1 }, { k: "esk_sikayet_dk", tr: "Şikayet eskalasyonu (dk)", en: "Complaint escalation (min)" },
      { k: "esk_talep_olasilik", tr: "Talep eskalasyon olasılığı (%)", en: "Request escalation probability (%)", yuzde: true, adim: 1 }, { k: "esk_talep_dk", tr: "Talep eskalasyonu (dk)", en: "Request escalation (min)" },
      { k: "esk_alarm_olasilik_kritik", tr: "Alarm olasılığı · kritik (%)", en: "Alarm probability · critical (%)", yuzde: true, adim: 0.05 }, { k: "esk_alarm_olasilik_yuksek", tr: "Alarm olasılığı · yüksek (%)", en: "Alarm probability · high (%)", yuzde: true, adim: 0.05 },
      { k: "esk_alarm_olasilik_orta", tr: "Alarm olasılığı · orta (%)", en: "Alarm probability · medium (%)", yuzde: true, adim: 0.05 }, { k: "esk_alarm_olasilik_standart", tr: "Alarm olasılığı · standart (%)", en: "Alarm probability · standard (%)", yuzde: true, adim: 0.05 },
      { k: "esk_alarm_dk", tr: "Alarm eskalasyonu (dk)", en: "Alarm escalation (min)" }, { k: "esk_alarm_tavan_saat", tr: "Alarm eskalasyon tavanı (saat/ay)", en: "Alarm escalation cap (h/month)", adim: 0.5 },
      { k: "esk_cagri_kritik", tr: "Arama beklentisi · kritik (adet/ay)", en: "Call expectation · critical (per month)", adim: 0.1 }, { k: "esk_cagri_yuksek", tr: "Arama beklentisi · yüksek", en: "Call expectation · high", adim: 0.1 },
      { k: "esk_cagri_orta", tr: "Arama beklentisi · orta", en: "Call expectation · medium", adim: 0.1 }, { k: "esk_cagri_standart", tr: "Arama beklentisi · standart", en: "Call expectation · standard", adim: 0.1 },
      { k: "esk_cagri_dk", tr: "Arama / eskalasyon süresi (dk)", en: "Call / escalation duration (min)" }] },
    { gr: "grEfor", alan: [
      { k: "kademe_yuksek_saat", tr: "Yüksek kademe (saat/ay)", en: "High tier (h/month)", adim: 0.5 }, { k: "kademe_orta_saat", tr: "Orta kademe (saat/ay)", en: "Medium tier (h/month)", adim: 0.5 },
      { k: "kademe_standart_saat", tr: "Standart kademe (saat/ay)", en: "Standard tier (h/month)", adim: 0.5 }, { k: "esik_yuksek", tr: "Yüksek eşik (skor ≥)", en: "High threshold (score ≥)" },
      { k: "esik_orta", tr: "Orta eşik (skor ≥)", en: "Medium threshold (score ≥)" }, { k: "sikayet_dk", tr: "Şikayet (dk/kayıt)", en: "Complaint (min each)" },
      { k: "talep_dk", tr: "Talep (dk/kayıt)", en: "Request (min each)" }, { k: "kayit_tam_payi", tr: "TAM'a düşen kayıt payı (%)", en: "Share needing a TAM (%)", yuzde: true },
      { k: "insan_tavan_saat", tr: "Şikayet/talep tavanı (saat/ay)", en: "Complaint/request cap (h/month)", adim: 0.5 }, { k: "alarm_dk", tr: "Alarm (dk/alarm)", en: "Alarm (min each)", adim: 0.5 },
      { k: "alarm_tavan_saat", tr: "Alarm tavanı (saat/ay)", en: "Alarm cap (h/month)", adim: 0.5 }, { k: "lokasyon_saat", tr: "Lokasyon (saat/ay)", en: "Location (h/month)", adim: 0.01 },
      { k: "servis_saat", tr: "Servis kategorisi (saat/ay)", en: "Service category (h/month)", adim: 0.05 }, { k: "karmasiklik_tavan", tr: "Karmaşıklık tavanı (saat/ay)", en: "Complexity cap (h/month)", adim: 0.5 },
      { k: "rapor_saat", tr: "Aylık rapor süresi (saat / rapor)", en: "Monthly report time (h / report)", adim: 0.25 }] },
    { gr: "grFatura", alan: [
      { k: "fatura_1m_saat", tr: "≥ 1 milyon TL", en: "≥ 1 million TL", adim: 0.25 }, { k: "fatura_2m_saat", tr: "≥ 2 milyon TL", en: "≥ 2 million TL", adim: 0.25 },
      { k: "fatura_4m_saat", tr: "≥ 4 milyon TL", en: "≥ 4 million TL", adim: 0.25 }, { k: "fatura_8m_saat", tr: "≥ 8 milyon TL", en: "≥ 8 million TL", adim: 0.25 }] },
    { gr: "grKritik", alan: [
      { k: "kritik_carpan", tr: "Kritik iletişim çarpanı", en: "Critical factor", adim: 0.05 }, { k: "yuksek_carpan", tr: "Yüksek", en: "High", adim: 0.05 },
      { k: "orta_carpan", tr: "Orta", en: "Medium", adim: 0.05 }, { k: "standart_carpan", tr: "Standart", en: "Standard", adim: 0.05 },
      { k: "sektor_yuksek_carpan", tr: "Sektör · yüksek duyarlılık", en: "Sector · high sensitivity", adim: 0.05 }, { k: "sektor_orta_carpan", tr: "Sektör · orta", en: "Sector · medium", adim: 0.05 },
      { k: "carpan_tavan", tr: "Toplam çarpan tavanı", en: "Total factor cap", adim: 0.05 }] },
    { gr: "grDenge", alan: [{ k: "en_cok_tasima", tr: "En çok taşıma / takas", en: "Max moves / swaps" }] }
  ];

  function el(etiket, stil, metin) { var e = document.createElement(etiket); if (stil) e.style.cssText = stil; if (metin != null) e.textContent = metin; return e; }
  function sayiMetni(v, dil, ondalik) { return v == null ? "—" : Number(v).toLocaleString(dil === "en" ? "en-US" : "tr-TR", { maximumFractionDigits: ondalik == null ? 1 : ondalik }); }
  function yuzde(v, dil) { return v == null ? "—" : "%" + sayiMetni(v * 100, dil, 0); }
  function isaretli(v, dil) { if (v == null) return "—"; var y = Math.round(v * 100); return (y > 0 ? "+" : "") + sayiMetni(y, dil, 0) + "%"; }
  function csrf() { try { var m = document.cookie.match(/(?:^|;\s*)tamlife_csrf=([^;]+)/); return m ? decodeURIComponent(m[1]) : ""; } catch (e) { return ""; } }
  function istek(yontem, url, govde, ham) {
    var h = { Accept: "application/json" };
    if (yontem !== "GET") h["X-CSRF-Token"] = csrf();
    if (govde !== undefined && !ham) h["Content-Type"] = "application/json";
    if (ham) h["Content-Type"] = "application/octet-stream";
    return fetch(url, { method: yontem, credentials: "same-origin", headers: h, body: govde === undefined ? undefined : ham ? govde : JSON.stringify(govde) }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok) {
          var d = j && j.detail, msg = (d && (d.mesaj || (typeof d === "string" ? d : null))) || (j && (j.mesaj || (j.error && j.error.message))) || ("HTTP " + r.status);
          var e = new Error(msg); e.kod = r.status; throw e;
        }
        return j && j.data !== undefined ? j.data : j;
      });
    });
  }
  function rozet(renk, zemin, metin) { return el("span", "display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:800;white-space:nowrap;color:" + renk + ";background:" + zemin + ";border:1px solid " + renk + "33", metin); }
  var KART = "background:#fff;border:1px solid " + C.cizgi + ";border-radius:12px;min-width:0";
  var DUGME = "display:inline-flex;align-items:center;gap:6px;min-height:34px;padding:0 14px;border-radius:8px;border:1px solid " + C.navy + ";background:" + C.navy + ";color:#fff;font-size:12px;font-weight:800;cursor:pointer";
  var DUGME2 = "display:inline-flex;align-items:center;min-height:32px;padding:0 12px;border-radius:8px;border:1px solid " + C.cizgi + ";background:#fff;color:" + C.navy + ";font-size:12px;font-weight:800;cursor:pointer";
  var GIRDI = "min-height:32px;width:100%;box-sizing:border-box;padding:0 8px;border-radius:8px;border:1px solid " + C.cizgi + ";background:#fff;color:" + C.metin + ";font-size:13px";
  var TH = "text-align:left;padding:7px 10px;font-size:11px;font-weight:800;color:" + C.ikincil + ";background:" + C.zemin + ";border-bottom:1px solid " + C.cizgi + ";white-space:nowrap";
  var TD = "padding:7px 10px;font-size:13px;color:" + C.metin + ";border-bottom:1px solid " + C.zemin + ";vertical-align:middle";

  function baslikKarti(m, baslik, demo, aciklama, uyari) {
    var k = el("div", KART + ";padding:16px;display:grid;gap:10px");
    var ust = el("div", "display:flex;flex-wrap:wrap;align-items:center;gap:10px");
    ust.appendChild(el("h2", "margin:0;font-size:17px;font-weight:900;color:" + C.navy, baslik));
    ust.appendChild(rozet(C.navy, "#fff7d6", demo));
    k.appendChild(ust);
    k.appendChild(el("p", "margin:0;font-size:13px;line-height:1.5;color:" + C.ikincil, aciklama));
    if (uyari) k.appendChild(el("p", "margin:0;padding:8px 10px;border-radius:8px;background:" + C.amberZ + ";border:1px solid " + C.amber + "33;font-size:12px;line-height:1.5;font-weight:700;color:" + C.amber, uyari));
    return k;
  }
  function kutu(etiket, deger, alt, renk) {
    var k = el("div", KART + ";padding:12px 14px;display:grid;gap:2px;align-content:start");
    k.appendChild(el("div", "font-size:11px;font-weight:800;color:" + C.ikincil + ";text-transform:uppercase;letter-spacing:.03em", etiket));
    k.appendChild(el("div", "font-size:22px;font-weight:900;color:" + (renk || C.navy) + ";font-family:ui-monospace,Consolas,monospace", deger));
    if (alt) k.appendChild(el("div", "font-size:11px;font-weight:700;color:" + C.soluk, alt));
    return k;
  }
  function kutuSerit(kutular) {
    var s = el("div", "display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(170px,1fr))");
    kutular.forEach(function (k) { s.appendChild(k); });
    return s;
  }
  function tablo(baslik, kolonlar, satirlar, bos) {
    var k = el("div", KART + ";overflow:hidden");
    if (baslik) k.appendChild(el("h3", "margin:0;padding:12px 14px 4px;font-size:13px;font-weight:900;color:" + C.navy, baslik));
    var kap = el("div", "overflow-x:auto");
    var t = el("table", "width:100%;border-collapse:collapse");
    var th = el("tr");
    kolonlar.forEach(function (c) { th.appendChild(el("th", TH + (c.sag ? ";text-align:right" : ""), c.baslik)); });
    var ust = el("thead"); ust.appendChild(th); t.appendChild(ust);
    var g = el("tbody");
    satirlar.forEach(function (s) {
      var tr = el("tr");
      kolonlar.forEach(function (c) {
        var td = el("td", TD + (c.sag ? ";text-align:right;font-family:ui-monospace,Consolas,monospace" : "") + (c.stil ? ";" + c.stil : ""));
        var v = c.hucre(s);
        if (v && v.nodeType) td.appendChild(v); else td.textContent = v == null ? "—" : String(v);
        tr.appendChild(td);
      });
      g.appendChild(tr);
    });
    t.appendChild(g); kap.appendChild(t); k.appendChild(kap);
    if (!satirlar.length && bos) k.appendChild(el("p", "margin:0;padding:12px 14px;font-size:13px;color:" + C.ikincil, bos));
    return k;
  }
  function dolulukCubugu(doluluk, durum, hedef, olcek, sonra, dil) {
    var kap = el("div", "display:grid;gap:3px;min-width:170px");
    var cubuk = el("div", "position:relative;height:10px;border-radius:999px;background:#eef2f7");
    var renk = (DURUM_RENK[durum] || DURUM_RENK.dengeli)[0];
    cubuk.appendChild(el("div", "height:100%;border-radius:999px;background:" + renk + ";width:" + Math.min(100, doluluk / olcek * 100) + "%"));
    [[hedef, C.yesil], [1, C.kirmizi]].forEach(function (c) { cubuk.appendChild(el("span", "position:absolute;top:-2px;bottom:-2px;width:2px;background:" + c[1] + "99;left:" + Math.min(100, c[0] / olcek * 100) + "%")); });
    kap.appendChild(cubuk);
    var m = el("div", "font-size:12px;font-weight:800;font-family:ui-monospace,Consolas,monospace;color:" + renk, yuzde(doluluk, dil) + (sonra != null ? "  →  " + yuzde(sonra, dil) : ""));
    kap.appendChild(m);
    return kap;
  }
  function hata(m, mesaj, tekrar) {
    var h = el("div", KART + ";padding:16px;display:flex;flex-wrap:wrap;gap:10px;align-items:center;color:" + C.kirmizi + ";font-weight:700;font-size:13px", mesaj);
    if (tekrar) { var b = el("button", DUGME2, m.tekrar); b.type = "button"; b.onclick = tekrar; h.appendChild(b); }
    return h;
  }

  // --- Kapasite Modeli ------------------------------------------------------------------------------------------------------------
  function kurModel(kok, dil) {
    var m = M[dil === "en" ? "en" : "tr"], d = { veri: null, hata: null, yukleniyor: true, kapandi: false, girdi: {} };
    var sayfa = el("div", "display:grid;gap:14px;font-family:inherit");
    kok.textContent = ""; kok.appendChild(sayfa);

    function sorgu() {
      var q = [];
      PARAMETRELER.forEach(function (g) { g.alan.forEach(function (a) {
        var v = d.girdi[a.k]; if (v == null || v === "") return;
        var n = parseFloat(String(v).replace(",", ".")); if (isNaN(n)) return;
        q.push(a.k + "=" + encodeURIComponent(a.yuzde ? n / 100 : n));
      }); });
      return q.length ? "?" + q.join("&") : "";
    }
    function yukle(sifirla) {
      if (sifirla) d.girdi = {};
      d.yukleniyor = true; d.hata = null; ciz();
      istek("GET", "/api/v1/skor/model" + sorgu()).then(function (v) {
        if (d.kapandi) return;
        d.veri = v; d.yukleniyor = false;
        if (sifirla || !Object.keys(d.girdi).length) PARAMETRELER.forEach(function (g) { g.alan.forEach(function (a) { var x = v.parametreler[a.k]; d.girdi[a.k] = a.yuzde ? Math.round(x * 100000) / 1000 : x; }); });
        ciz();
      }).catch(function (e) { if (d.kapandi) return; d.hata = e.message || m.yuklenemedi; d.yukleniyor = false; ciz(); });
    }
    function parametreBolumu() {
      var det = el("details", KART + ";padding:12px 14px");
      det.appendChild(el("summary", "cursor:pointer;font-size:13px;font-weight:900;color:" + C.navy, m.parametreler));
      var ic = el("div", "display:grid;gap:12px;margin-top:10px");
      PARAMETRELER.forEach(function (g) {
        var b = el("div", "display:grid;gap:6px");
        b.appendChild(el("div", "font-size:11px;font-weight:800;color:" + C.ikincil + ";text-transform:uppercase", m[g.gr]));
        var izgara = el("div", "display:grid;gap:8px;grid-template-columns:repeat(auto-fill,minmax(190px,1fr))");
        g.alan.forEach(function (a) {
          var et = el("label", "display:grid;gap:3px;font-size:11px;font-weight:700;color:" + C.ikincil);
          et.appendChild(el("span", "", dil === "en" ? a.en : a.tr));
          var gi = el("input", GIRDI); gi.type = "number"; gi.step = String(a.adim || (a.yuzde ? 1 : 1)); gi.value = d.girdi[a.k] == null ? "" : d.girdi[a.k];
          gi.addEventListener("input", function () { d.girdi[a.k] = gi.value; });
          gi.addEventListener("keydown", function (e) { if (e.key === "Enter") yukle(false); });
          et.appendChild(gi); izgara.appendChild(et);
        });
        b.appendChild(izgara); ic.appendChild(b);
      });
      var dg = el("div", "display:flex;flex-wrap:wrap;gap:8px");
      var h = el("button", DUGME, m.hesapla); h.type = "button"; h.onclick = function () { yukle(false); };
      var v = el("button", DUGME2, m.varsayilan); v.type = "button"; v.onclick = function () { yukle(true); };
      dg.appendChild(h); dg.appendChild(v); ic.appendChild(dg);
      det.appendChild(ic);
      return det;
    }
    function denge(r) {
      var n = r.tamlar.length, k = el("div", KART + ";padding:14px;display:grid;gap:12px");
      k.appendChild(el("h3", "margin:0;font-size:13px;font-weight:900;color:" + C.navy, m.dengeBaslik));
      var s = el("div", "display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(200px,1fr))");
      function mini(ad, st, alt, renk) {
        var c = el("div", "border:1px solid " + C.cizgi + ";border-radius:10px;padding:10px 12px;display:grid;gap:2px;background:" + C.zemin);
        c.appendChild(el("div", "font-size:11px;font-weight:800;color:" + C.ikincil, ad));
        c.appendChild(el("div", "font-size:18px;font-weight:900;font-family:ui-monospace,Consolas,monospace;color:" + renk, yuzde(st.cv, dil) + " " + m.cv));
        c.appendChild(el("div", "font-size:11px;font-weight:700;color:" + C.ikincil, m.oran + ": " + sayiMetni(st.oran, dil, 2) + "× · " + m.bantta(st.bant_ici, n)));
        if (alt) c.appendChild(el("div", "font-size:11px;font-weight:700;color:" + C.soluk, alt));
        return c;
      }
      s.appendChild(mini(m.simdi, r.denge.once, "", C.kirmizi));
      s.appendChild(mini(m.oneriSonrasi, r.denge.sonra, m.tasinir(r.denge.tasinan), C.yesil));
      s.appendChild(mini(m.sifirdan, r.denge.sifirdan, m.tasinirSifir(r.denge.sifirdan.tasinan), C.mavi));
      k.appendChild(s);
      if (!r.oneriler.length) { k.appendChild(el("p", "margin:0;font-size:13px;color:" + C.ikincil, m.oneriYok)); return k; }
      k.appendChild(el("p", "margin:0;font-size:12px;color:" + C.soluk + ";font-weight:700", m.oneriNot));
      var sat = r.oneriler.map(function (o, i) { o.sira = i + 1; return o; });
      k.appendChild(tablo("", [
        { baslik: "#", hucre: function (o) { return o.sira; } },
        { baslik: m.tur, hucre: function (o) { return rozet(o.tur === "takas" ? C.mavi : C.navy, o.tur === "takas" ? C.maviZ : "#fff7d6", o.tur === "takas" ? m.takas : m.tasi); } },
        { baslik: m.ad, hucre: function (o) { return o.musteri + (o.karsi_musteri ? "  ⇄  " + o.karsi_musteri : ""); }, stil: "font-weight:700;max-width:340px" },
        { baslik: m.saat, hucre: function (o) { return sayiMetni(o.saat, dil) + (o.karsi_saat != null ? " / " + sayiMetni(o.karsi_saat, dil) : ""); }, sag: true },
        { baslik: m.kimden, hucre: function (o) { return o.kimden + " " + yuzde(o.sonra[o.kimden], dil); } },
        { baslik: m.kime, hucre: function (o) { return o.kime + " " + yuzde(o.sonra[o.kime], dil); } }
      ], sat));
      return k;
    }
    function kritikRozet(c) {
      var renk = { kritik: [C.kirmizi, C.kirmiziZ], yuksek: [C.amber, C.amberZ], orta: [C.mavi, C.maviZ], standart: [C.ikincil, C.zemin] }[c.kritiklik] || [C.ikincil, C.zemin];
      var z = rozet(renk[0], renk[1], m.kritikSeviye[c.kritiklik] || c.kritiklik);
      if (c.kritiklik_nedenleri && c.kritiklik_nedenleri.length) z.title = c.kritiklik_nedenleri.join(" · ");
      return z;
    }
    function musteriKolonlari() {
      return [
        { baslik: m.ad, hucre: function (c) { return c.ad; }, stil: "font-weight:700;max-width:260px" },
        { baslik: m.sektor, hucre: function (c) { var z = el("span", "", c.sektor || "—"); z.title = m.sektorSinifi[c.sektor_sinifi] || ""; return z; } },
        { baslik: m.tam, hucre: function (c) { return c.tam || "—"; } },
        { baslik: m.kritiklik, hucre: kritikRozet },
        { baslik: m.skor, hucre: function (c) { return c.skor == null ? "—" : sayiMetni(c.skor, dil); }, sag: true },
        { baslik: m.taban, hucre: function (c) { return sayiMetni(c.taban, dil); }, sag: true },
        { baslik: m.insan, hucre: function (c) { return sayiMetni(c.insan, dil); }, sag: true },
        { baslik: m.alarm, hucre: function (c) { return sayiMetni(c.alarm, dil); }, sag: true },
        { baslik: m.esk, hucre: function (c) { var z = el("span", "", sayiMetni(c.eskalasyon, dil)); z.title = ["sikayet", "talep", "alarm", "cagri"].map(function (k) { return m.kuralAd[k] + ": " + sayiMetni(c.esk_kural_saat[k], dil, 2) + " h · " + sayiMetni(c.esk_kural_adet[k], dil, 2) + "/" + (dil === "en" ? "month" : "ay"); }).join("\n"); return z; }, sag: true },
        { baslik: m.carpan, hucre: function (c) { return "×" + sayiMetni(c.carpan, dil, 2); }, sag: true },
        { baslik: m.fatura, hucre: function (c) { return c.fatura_tl ? sayiMetni(c.fatura_tl / 1e6, dil, 1) + " M₺ · +" + sayiMetni(c.fatura, dil) : "—"; }, sag: true },
        { baslik: m.karma, hucre: function (c) { return sayiMetni(c.karmasiklik, dil); }, sag: true },
        { baslik: m.rapor, hucre: function (c) { return sayiMetni(c.rapor, dil); }, sag: true },
        { baslik: m.mesaiDisiOran, hucre: function (c) { return yuzde(c.mesai_disi_oran, dil); }, sag: true },
        { baslik: m.toplam, hucre: function (c) { return sayiMetni(c.saat, dil); }, sag: true },
        { baslik: m.yukK, hucre: function (c) { return sayiMetni(c.yuk, dil); }, sag: true, stil: "font-weight:900" }
      ];
    }
    function tumMusteriler(r) {
      var det = el("details", KART + ";padding:12px 14px");
      det.open = !!d.tumAcik; det.addEventListener("toggle", function () { d.tumAcik = det.open; });
      det.appendChild(el("summary", "cursor:pointer;font-size:13px;font-weight:900;color:" + C.navy, m.tumMusteriler + " (" + r.musteriler.length + ")"));
      var kap = el("div", "display:grid;gap:8px;margin-top:10px");
      var gi = el("input", GIRDI + ";max-width:360px"); gi.type = "search"; gi.placeholder = m.ara; gi.value = d.ara || "";
      var sonuc = el("div"), say = el("div", "font-size:12px;font-weight:700;color:" + C.soluk);
      var yerel = dil === "en" ? "en-US" : "tr-TR";
      function liste() {
        var q = (d.ara || "").toLocaleLowerCase(yerel);
        var sat = r.musteriler.filter(function (c) { return !q || [c.ad, c.tam, c.sektor].join(" ").toLocaleLowerCase(yerel).indexOf(q) >= 0; });
        sonuc.textContent = ""; sonuc.appendChild(tablo("", musteriKolonlari(), sat)); say.textContent = m.gosterilen(sat.length, r.musteriler.length);
      }
      gi.addEventListener("input", function () { d.ara = gi.value; liste(); });
      kap.appendChild(gi); kap.appendChild(say); kap.appendChild(sonuc); det.appendChild(kap); liste();
      return det;
    }
    function bilgiKarti(baslik, metin, amber) {
      var k = el("div", KART + ";padding:12px 14px;display:grid;gap:4px" + (amber ? ";border-color:" + C.amber + "55;background:" + C.amberZ : ""));
      k.appendChild(el("h3", "margin:0;font-size:13px;font-weight:900;color:" + (amber ? C.amber : C.navy), baslik));
      k.appendChild(el("p", "margin:0;font-size:13px;line-height:1.55;color:" + C.ikincil, metin));
      return k;
    }
    function kuralSeti(r) {
      var p = r.parametreler, k = el("div", KART + ";overflow:hidden");
      k.appendChild(tablo(m.kuralBaslik, [
        { baslik: m.kural, hucre: function (x) { return m.kuralAd[x.kural]; }, stil: "font-weight:800;color:" + C.navy },
        { baslik: m.kosul, hucre: function (x) { return m.kuralKosul(x, p); }, stil: "max-width:520px" },
        { baslik: m.sure, hucre: function (x) { return sayiMetni(x.sure_dk, dil, 0) + " " + (dil === "en" ? "min" : "dk"); }, sag: true },
        { baslik: m.mesaiDisiKayit, hucre: function (x) { return x.mesai_disi_kayit == null ? "—" : sayiMetni(x.mesai_disi_kayit, dil, 0); }, sag: true },
        { baslik: m.beklenen, hucre: function (x) { return sayiMetni(x.adet, dil, 0); }, sag: true, stil: "font-weight:900" },
        { baslik: m.saatAy, hucre: function (x) { return sayiMetni(x.saat, dil, 0); }, sag: true, stil: "font-weight:900" }
      ], r.kural_seti));
      k.appendChild(el("p", "margin:0;padding:8px 14px 12px;font-size:12px;font-weight:700;color:" + C.soluk, m.kuralNot(p)));
      return k;
    }
    function icerik(r) {
      var f = document.createDocumentFragment();
      var o = r.ozet, dol = o.ekip_doluluk, p = r.parametreler;
      f.appendChild(kutuSerit([
        kutu(m.kpiTam, sayiMetni(o.tam, dil, 0), ""), kutu(m.kpiMusteri, sayiMetni(o.musteri, dil, 0), m.kpiMusteriAlt(o.atanmamis)),
        kutu(m.kpiDoluluk, yuzde(dol, dil), m.kpiDolulukAlt(o.toplam_saat, o.toplam_kapasite), dol > 1 ? C.kirmizi : dol > p.hedef_doluluk ? C.amber : C.yesil),
        kutu(m.kpiEsk, sayiMetni(o.esk_adet, dil, 0), m.kpiEskAlt(o.esk_adet, o.mesai_disi_saat)),
        kutu(m.kpiMesaiDisi, yuzde(o.mesai_disi_pay, dil), m.kpiMesaiDisiAlt(o.mesai_disi_saat, o.gercek_saat)),
        kutu(m.kpiDenge, yuzde(r.denge.once.cv, dil) + " → " + yuzde(r.denge.sonra.cv, dil), m.cv + ": " + m.simdi + " → " + m.oneriSonrasi),
        kutu(m.kpiBant, r.denge.once.bant_ici + " → " + r.denge.sonra.bant_ici, "/ " + r.tamlar.length + " · ±" + Math.round(p.denge_bandi * 100) + "%")
      ]));
      f.appendChild(bilgiKarti(m.spocBaslik, m.spocMetin(p), false));
      f.appendChild(kuralSeti(r));
      var kp = r.veri_kapsami;
      f.appendChild(bilgiKarti(m.kapsamBaslik, m.kapsamMetin(kp) + (kp.fatura < kp.musteri * 0.2 ? " — " + m.kapsamUyari(kp) : ""), kp.fatura < kp.musteri * 0.2));
      var olcek = Math.max(1.3, r.tamlar.reduce(function (a, t) { return Math.max(a, t.doluluk); }, 0) * 1.05);
      var sonraAd = {}; r.sonra.forEach(function (s) { sonraAd[s.ad] = s.doluluk; });
      var hedef = p.hedef_doluluk;
      f.appendChild(tablo(m.tamTablo + " — " + Math.round(hedef * 100) + "% " + m.hedefCizgi + " (yeşil), 100% (kırmızı)", [
        { baslik: m.tam, hucre: function (t) { return t.ad; }, stil: "font-weight:800;color:" + C.navy },
        { baslik: m.musteri, hucre: function (t) { return t.musteri; }, sag: true },
        { baslik: m.yukK, hucre: function (t) { return sayiMetni(t.yuk, dil, 0); }, sag: true },
        { baslik: m.kapasite, hucre: function (t) { return sayiMetni(t.kapasite, dil, 0); }, sag: true },
        { baslik: m.doluluk + "  (" + m.simdi + " → " + m.oneriSonrasi + ")", hucre: function (t) { return dolulukCubugu(t.doluluk, t.durum, hedef, olcek, sonraAd[t.ad], dil); } },
        { baslik: m.ekibe, hucre: function (t) { return rozet(t.bant_ici ? C.yesil : C.amber, t.bant_ici ? C.yesilZ : C.amberZ, isaretli(t.ekibe_gore, dil)); } },
        { baslik: m.durum, hucre: function (t) { var c = DURUM_RENK[t.durum]; return rozet(c[0], c[1], m[t.durum]); } },
        { baslik: m.mesaiDisi, hucre: function (t) { return sayiMetni(t.mesai_disi, dil, 0) + " · " + sayiMetni(t.mesai_disi_haftalik, dil, 1) + " / " + (dil === "en" ? "wk" : "hf"); }, sag: true },
        { baslik: m.eskAdet, hucre: function (t) { return sayiMetni(t.esk_adet, dil, 0); }, sag: true },
        { baslik: m.kritikM, hucre: function (t) { return t.kritiklikler.kritik + " / " + t.kritiklikler.yuksek; }, sag: true },
        { baslik: m.kademe, hucre: function (t) { return t.kademeler.yuksek + "/" + t.kademeler.orta + "/" + t.kademeler.standart; }, sag: true },
        { baslik: m.mevcut, hucre: function (t) { return t.mevcut_agirlik == null ? "—" : sayiMetni(t.mevcut_agirlik, dil); }, sag: true }
      ], r.tamlar));
      f.appendChild(denge(r));
      f.appendChild(tablo(m.enYuksek, musteriKolonlari(), r.en_yuksek_efor));
      f.appendChild(tumMusteriler(r));
      return f;
    }
    function ciz() {
      sayfa.textContent = "";
      sayfa.appendChild(baslikKarti(m, m.modelBaslik, m.modelDemo, m.modelAciklama, m.uyari));
      if (d.hata && !d.veri) { sayfa.appendChild(hata(m, d.hata, function () { yukle(false); })); return; }
      if (!d.veri) { sayfa.appendChild(el("div", "font-size:13px;color:" + C.ikincil, m.yukleniyor)); return; }
      if (d.yukleniyor) sayfa.appendChild(el("div", "font-size:12px;font-weight:700;color:" + C.soluk, m.yukleniyor));
      if (d.hata) sayfa.appendChild(hata(m, d.hata, function () { yukle(false); }));
      sayfa.appendChild(icerik(d.veri));
      sayfa.appendChild(parametreBolumu());
      var nasil = el("details", KART + ";padding:12px 14px");
      nasil.appendChild(el("summary", "cursor:pointer;font-size:13px;font-weight:900;color:" + C.navy, m.nasil));
      nasil.appendChild(el("p", "margin:8px 0 0;font-size:13px;line-height:1.6;color:" + C.ikincil, m.nasilMetin));
      sayfa.appendChild(nasil);
    }
    kok.__modelKapat = function () { d.kapandi = true; };
    ciz(); yukle(false);
  }

  // --- Excel Modeli ---------------------------------------------------------------------------------------------------------------
  function kurExcel(kok, dil) {
    var m = M[dil === "en" ? "en" : "tr"], d = { veri: null, hata: null, okunuyor: false, kapandi: false, dosya: "" };
    var sayfa = el("div", "display:grid;gap:14px;font-family:inherit");
    kok.textContent = ""; kok.appendChild(sayfa);
    var girdi = el("input"); girdi.type = "file"; girdi.accept = ".xlsx"; girdi.style.display = "none";
    girdi.addEventListener("change", function () {
      var f = girdi.files && girdi.files[0]; if (!f) return;
      d.dosya = f.name; d.okunuyor = true; d.hata = null; ciz();
      istek("PUT", "/api/v1/skor/model/excel?dosya=" + encodeURIComponent(f.name), f, true).then(function (v) {
        if (d.kapandi) return; d.veri = v; d.okunuyor = false; ciz();
      }).catch(function (e) { if (d.kapandi) return; d.hata = e.message || m.yuklenemedi; d.okunuyor = false; ciz(); });
      girdi.value = "";
    });
    function secici() {
      var k = el("div", KART + ";padding:14px;display:flex;flex-wrap:wrap;gap:12px;align-items:center");
      var b = el("button", DUGME, d.veri ? m.dosyaDegistir : m.dosyaSec); b.type = "button"; b.disabled = d.okunuyor; b.onclick = function () { girdi.click(); };
      k.appendChild(b);
      k.appendChild(el("span", "font-size:12px;font-weight:700;color:" + C.ikincil, d.okunuyor ? m.okunuyor : d.dosya || m.kaydedilmez));
      if (d.dosya && !d.okunuyor) k.appendChild(el("span", "font-size:12px;color:" + C.soluk + ";font-weight:700", m.kaydedilmez));
      return k;
    }
    function karsilastirma(r) {
      var k = r.karsilastirma, kap = el("div", KART + ";padding:14px;display:grid;gap:10px");
      kap.appendChild(el("h3", "margin:0;font-size:13px;font-weight:900;color:" + C.navy, m.karsilastirma));
      kap.appendChild(kutuSerit([
        kutu(m.kEslesen, k.eslesen + " / " + r.musteri, yuzde(k.eslesme_orani, dil) + " · " + k.panel_musteri + " panel"),
        kutu(m.kAyni, k.ayni_tam_orani == null ? "—" : yuzde(k.ayni_tam_orani, dil), k.ayni_tam + " / " + k.eslesen),
        kutu(m.kPuanSkor, k.puan_skor_spearman == null ? "—" : sayiMetni(k.puan_skor_spearman, dil, 2), ""),
        kutu(m.kPuanEfor, k.puan_efor_spearman == null ? "—" : sayiMetni(k.puan_efor_spearman, dil, 2), ""),
        kutu(m.kTamYuk, k.tam_yuk_spearman == null ? "—" : sayiMetni(k.tam_yuk_spearman, dil, 2), k.ortak_tam + " TAM")
      ]));
      kap.appendChild(el("p", "margin:0;font-size:13px;color:" + C.ikincil, m.kExcelDenge + ": " + yuzde(r.denge.cv, dil) + " " + m.cv + " · " + m.kModelDenge + ": " + yuzde(k.model.denge.cv, dil) + " " + m.cv + " (" + m.oran + " " + sayiMetni(k.model.denge.oran, dil, 2) + "×)"));
      kap.appendChild(el("p", "margin:0;font-size:12px;font-weight:700;color:" + C.soluk, m.kNot));
      return kap;
    }
    function dagilim(r) {
      var k = el("div", KART + ";padding:14px;display:grid;gap:8px");
      k.appendChild(el("h3", "margin:0;font-size:13px;font-weight:900;color:" + C.navy, m.dagilim));
      var izgara = el("div", "display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(220px,1fr))");
      Object.keys(r.puan.boyut_dagilimi).forEach(function (ad) {
        var dg = r.puan.boyut_dagilimi[ad], toplam = Object.keys(dg).reduce(function (a, x) { return a + dg[x]; }, 0), b = el("div", "display:grid;gap:4px");
        b.appendChild(el("div", "font-size:12px;font-weight:800;color:" + C.ikincil, m[ad] + " (" + yuzde(r.agirlik[ad], dil) + ")"));
        Object.keys(dg).sort(function (a, c) { return parseFloat(a) - parseFloat(c); }).forEach(function (p) {
          var s = el("div", "display:flex;align-items:center;gap:8px;font-size:12px;font-weight:700");
          s.appendChild(el("span", "width:28px;text-align:right;color:" + C.navy + ";font-family:ui-monospace,Consolas,monospace", sayiMetni(parseFloat(p), dil, 0)));
          var cb = el("div", "flex:1;height:8px;border-radius:999px;background:#eef2f7"); cb.appendChild(el("div", "height:100%;border-radius:999px;background:" + C.navy + ";width:" + dg[p] / toplam * 100 + "%"));
          s.appendChild(cb); s.appendChild(el("span", "width:60px;color:" + C.ikincil, dg[p] + " · " + yuzde(dg[p] / toplam, dil)));
          b.appendChild(s);
        });
        izgara.appendChild(b);
      });
      k.appendChild(izgara);
      return k;
    }
    function icerik(r) {
      var f = document.createDocumentFragment(), n = r.tamlar.length;
      f.appendChild(kutuSerit([
        kutu(m.eKpiMusteri, sayiMetni(r.musteri, dil, 0), r.atlanan ? m.atlanan(r.atlanan) : m.agirliklar + ": " + ["altyapi", "operasyonel", "stratejik"].filter(function (a) { return r.agirlik[a] != null; }).map(function (a) { return m[a] + " " + yuzde(r.agirlik[a], dil); }).join(" · ")),
        kutu(m.eKpiTam, sayiMetni(r.tam, dil, 0), ""),
        kutu(m.eKpiDenge, yuzde(r.denge.cv, dil), m.oran + " " + sayiMetni(r.denge.oran, dil, 2) + "× · " + m.eKpiBant(r.denge.bant_ici, n), C.yesil),
        kutu(m.eKpiAdet, yuzde(r.adet_dengesi.cv, dil), r.adet_dengesi.en_az + "–" + r.adet_dengesi.en_cok + " " + m.musteri.toLowerCase()),
        kutu(m.eKpiPuan, sayiMetni(r.puan.ort, dil, 2), m.eKpiPuanAlt(r.puan.benzersiz))
      ]));
      f.appendChild(tablo(m.eTablo, [
        { baslik: m.tam, hucre: function (t) { return t.ad; }, stil: "font-weight:800;color:" + C.navy },
        { baslik: m.musteri, hucre: function (t) { return t.musteri; }, sag: true },
        { baslik: m.eYuk, hucre: function (t) { return sayiMetni(t.yuk, dil, 1); }, sag: true, stil: "font-weight:900" },
        { baslik: m.ekibe, hucre: function (t) { return rozet(t.bant_ici ? C.yesil : C.amber, t.bant_ici ? C.yesilZ : C.amberZ, isaretli(t.ekibe_gore, dil)); } },
        { baslik: m.eOrt, hucre: function (t) { return sayiMetni(t.ort_puan, dil, 2); }, sag: true },
        { baslik: m.eYuksek, hucre: function (t) { return t.yuksek_musteri; }, sag: true },
        { baslik: m.eSegment, hucre: function (t) { return Object.keys(t.segmentler).map(function (s) { return s + " " + t.segmentler[s]; }).join(" · "); } },
        { baslik: m.ePanelDol, hucre: function (t) { return t.panel_doluluk == null ? "—" : yuzde(t.panel_doluluk, dil); }, sag: true },
        { baslik: m.ePanelMus, hucre: function (t) { return t.panel_musteri == null ? "—" : t.panel_musteri; }, sag: true }
      ], r.tamlar));
      f.appendChild(karsilastirma(r));
      f.appendChild(dagilim(r));
      return f;
    }
    function ciz() {
      sayfa.textContent = "";
      sayfa.appendChild(girdi);
      sayfa.appendChild(baslikKarti(m, m.excelBaslik, m.excelDemo, m.excelAciklama, ""));
      sayfa.appendChild(secici());
      if (d.hata) sayfa.appendChild(hata(m, d.hata));
      if (d.veri) sayfa.appendChild(icerik(d.veri));
      else if (!d.okunuyor && !d.hata) sayfa.appendChild(el("div", "font-size:13px;color:" + C.ikincil, m.dosyaYok));
    }
    kok.__modelKapat = function () { d.kapandi = true; };
    ciz();
  }

  function kur(kok, ayar) { var dil = ayar && ayar.dil === "en" ? "en" : "tr"; if (ayar && ayar.tur === "excel") kurExcel(kok, dil); else kurModel(kok, dil); }
  function kaldir(kok) { if (kok && kok.__modelKapat) kok.__modelKapat(); if (kok) kok.textContent = ""; }
  window.TamlifeUtilModel = { kur: kur, kaldir: kaldir };
})();

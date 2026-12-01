/*! TAMLIFE (c) 2026 Giray Sav - Tum haklari saklidir. Izinsiz kopyalanamaz, dagitilamaz. */
/* YZ Analizi paneli (2026-11-29): sagdan acilan cekmece. Musteri kartindan acilirsa o musteriye odakli, portfoy sayfasindan acilirsa tum portfoy.
   Iki mod (sunucu: GET /api/v1/yz/durum -> ajan_modu):
   - hizli (varsayilan; GPU'suz / yavas sunucu): panel verisi KURALLARLA ANINDA analiz edilir, rapor birkac saniyede cizilir (model kapaliyken de calisir);
     yerel YZ modeli ayarliysa kisa bir yonetici yorumu ARKADAN eklenir (dakikalar surebilir: rapor okunurken ust bantta ilerleme, iptal edilebilir).
   - ajan (hizli donanim): model panel verisini salt okunur araclarla kendisi sorgular; adimlari (dusunce, arac cagrisi, sonuc ozeti, sure) canli gorunur.
   Rapor bicimi sabit: Ozet / Bulgular / Riskler / Oneriler / Eksik veri. Modele gercek ad gitmez (kodlu); yanitta adlar yerelde geri konur.
   React'tan bagimsiz; sayfalar window.TamlifeYz.ac({musteriId, musteriAd, dil}) ile acar. Uclar: GET /api/v1/yz/durum, POST /api/v1/yz/analiz,
   GET|DELETE /api/v1/yz/analiz/{id}, GET /api/v1/yz/gecmis[/{id}]. */
(function () {
  "use strict";
  var C = { navy: "#002855", metin: "#0f172a", ikincil: "#475569", soluk: "#94a3b8", cizgi: "#e2e8f0", zemin: "#f8fafc", yesil: "#047857", yesilZ: "#ecfdf5",
    amber: "#b45309", amberZ: "#fffbeb", kirmizi: "#b91c1c", kirmiziZ: "#fef2f2", mavi: "#1d4ed8", maviZ: "#eff6ff", sari: "#ffc72c" };
  var M = {
    tr: {
      baslik: "YZ Analizi", musteriOdak: "Odak müşteri", portfoy: "Tüm portföy", kapat: "Kapat",
      aciklama: "Ajan panel verisini kendisi sorgular, adım adım düşünür ve kanıta dayalı öneri üretir. Model sizin altyapınızda çalışır; veri dışarıya (bulut API) gitmez.",
      aciklamaHizli: "Panel verisi kurallarla anında analiz edilir (trend, CI yoğunlaşması, bekleyen kayıtlar, devre kalitesi, erken uyarı); rapor birkaç saniyede hazır olur. Ardından yerel YZ modeli kısa bir yönetici yorumu ekler. Model sizin altyapınızda çalışır; veri dışarıya (bulut API) gitmez.",
      hazirDegil: "YZ ajanı şu an kapalı", eksik: "Sunucuda şu ayarlar gerekli", model: "Yerel model", mod: { takma: "Yerel ağ · takma adlı", gercek: "Bu sunucuda · gerçek adlar", sayi: "Yalnız sayılar" },
      aciklamaYorumsuz: "Panel verisi kurallarla anında analiz edilir (trend, CI yoğunlaşması, bekleyen kayıtlar, devre kalitesi, erken uyarı); rapor birkaç saniyede hazır olur. YZ yorumu yönetici tarafından kapatılmıştır; kural tabanlı analiz çalışır.",
      kapatOnay: "Analiz (YZ yorumu) hâlâ sürüyor. Kapatırsanız iptal edilir. Yine de kapatılsın mı?",
      yorumKapali: "YZ yorumu şu an kapalı; kural tabanlı analiz yine de çalışır. Yorum için sunucuda gerekli ayarlar", uygulamaBaslar: "Model gerektiğinde başlatılır, boşta kalınca kapanır",
      odak: "Odak notu (isteğe bağlı)", odakIpucu: "YZ yorumunun neye odaklanmasını istersiniz? Örn. yarınki toplantı için öne çıkan riskleri vurgula…",
      odakMusteri: ["Yarınki müşteri toplantısına hazırlık için en önemli riskleri öne çıkar.", "Bu ay rapora girmesi gereken konuları vurgula."],
      odakPortfoy: ["İlk hafta hangi müşterilere öncelik verilmeli, vurgula.", "Ekip yükü ve erken uyarı birlikte değerlendirilsin."],
      kuralHazir: "Kural tabanlı analiz hazır", yorumSirada: "YZ yorumu sırada: başka bir yorum üretiliyor…", yorumHazirlaniyor: "YZ yorumu hazırlanıyor…",
      yorumSure: function (t) { return "Bu sunucuda birkaç dakika sürebilir" + (t ? " (son ölçüm ≈ " + (t >= 90 ? Math.round(t / 60) + " dk" : Math.round(t) + " sn") + ")" : "") + ". Rapor aşağıda okunabilir."; },
      yorumIste: "YZ yorumu da iste", yorumIsteNot: "Bu sunucuda birkaç dakika sürer; rapor yorum beklenmeden okunur. İsterseniz rapor hazır olduktan sonra da eklenebilir.",
      yorumOtomatik: "Bu sunucuda YZ yorumu her analize otomatik eklenir (birkaç dakika sürebilir).",
      yorumTekrar: "Yeniden dene",
      yorumEkle: "YZ yorumu ekle", yorumEkleNot: "Kural tabanlı rapor hazır. İsterseniz yerel YZ modeli kısa bir yönetici yorumu da yazsın; bu sunucuda birkaç dakika sürer.",
      yorumIptalEt: "Yorumu iptal et", yorumHazir: "YZ yorumu hazır (raporun sonunda)", yorumHata: "YZ yorumu alınamadı", yorumIptal: "YZ yorumu iptal edildi", yorumOnbellek: "Aynı bulgular için önceki yorum kullanıldı.",
      kullanimHizli: function (u, s) { return "Kural tabanlı analiz · " + u.arac + " veri sorgusu · " + u.bulgu + " bulgu" + (u.tur ? " · YZ yorumu · " + (u.girdi_token + u.cikti_token).toLocaleString("tr-TR") + " token" : "") + " · " + s + " sn"; },
      soru: "Sorunuz", soruIpucu: "Ne öğrenmek istiyorsunuz? Örn. bu müşterinin risklerini derinlemesine analiz et ve öneri ver…",
      onerilenler: "Hızlı sorular", calistir: "Analizi başlat", iptal: "İptal et", yeni: "Yeni analiz",
      onMusteri: [
        "Bu müşterinin risklerini derinlemesine analiz et; trend, CI yoğunlaşması ve açık kayıtları birlikte değerlendirip öncelikli öneriler ver.",
        "Son aylardaki şikayet ve alarm trendini yorumla. Tekrarlayan bir arıza ya da kötüleşme var mı?",
        "Bu ayki rapor için hangi konulara dikkat etmeliyim? Kanıtlarıyla yaz."
      ],
      onPortfoy: [
        "Portföyde en riskli müşterileri bul, nedenleriyle öncelik sırasına koy ve ilk haftada yapılacakları öner.",
        "Ekip yükünü değerlendir: kim aşırı yüklü, hangi müşteriler dengelenmeli?",
        "Erken uyarıdaki müşterilerde ortak bir örüntü var mı?"
      ],
      calisiyor: "Ajan çalışıyor", adimlar: "Ajan adımları", dusunce: "Düşünce", arac: "Araç", gecen: function (s) { return s + " sn"; }, bekleniyor: "Ajan ilk adımı hazırlıyor…",
      araclar: { portfoy_ozeti: "Portföy özeti", musteri_listesi: "Müşteri listesi", musteri_detayi: "Müşteri detayı", kayit_trendi: "Kayıt trendi", ci_kirilimi: "CI kırılımı",
        kategori_dagilimi: "Kategori dağılımı", acik_kayitlar: "Açık kayıtlar", erken_uyari_listesi: "Erken uyarı listesi", ekip_yuku: "Ekip yükü", devre_performansi: "Devre performansı" },
      rapor: "Analiz raporu", kopyala: "Metni kopyala", kopyalandi: "Kopyalandı", tamam: "Tamamlandı", hata: "Analiz tamamlanamadı", iptalEdildi: "Analiz iptal edildi",
      kullanim: function (u, s) { return u.arac + " araç çağrısı · " + u.tur + " tur · " + (u.girdi_token + u.cikti_token).toLocaleString("tr-TR") + " token · " + s + " sn"; },
      sinir: "Araç ya da süre sınırına ulaşıldı; rapor eldeki verilerle yazıldı.",
      gecmis: "Geçmiş analizler", gecmisYok: "Henüz analiz yok.", ac: "Aç", yukleniyor: "Yükleniyor…", tekrar: "Tekrar dene",
      uyari: "Bu analiz TAM'ın iç kullanımı içindir; müşteriye iletilecek metin değildir. Sayıları kaynak araçla birlikte kontrol edin."
    },
    en: {
      baslik: "AI Analysis", musteriOdak: "Focus customer", portfoy: "Whole portfolio", kapat: "Close",
      aciklama: "The agent queries panel data itself, reasons step by step and produces evidence-based recommendations. The model runs on your own infrastructure; no data goes to an outside (cloud) API.",
      aciklamaHizli: "Panel data is analysed instantly by rules (trend, CI concentration, pending records, circuit quality, early warning); the report is ready in seconds. The local AI model then adds a short management commentary. The model runs on your own infrastructure; no data goes to an outside (cloud) API.",
      aciklamaYorumsuz: "Panel data is analysed instantly by rules (trend, CI concentration, pending records, circuit quality, early warning); the report is ready in seconds. The AI commentary has been turned off by the administrator; the rule-based analysis works.",
      kapatOnay: "The analysis (AI commentary) is still running. Closing cancels it. Close anyway?",
      yorumKapali: "The AI commentary is currently off; the rule-based analysis still works. For commentary the server needs these settings", uygulamaBaslar: "The model starts on demand and stops when idle",
      odak: "Focus note (optional)", odakIpucu: "What should the AI commentary focus on? E.g. highlight the risks that matter for tomorrow's meeting…",
      odakMusteri: ["Highlight the most important risks to prepare for tomorrow's customer meeting.", "Emphasise the topics that must go into this month's report."],
      odakPortfoy: ["Highlight which customers to prioritise in the first week.", "Weigh team load and early warnings together."],
      kuralHazir: "Rule-based analysis ready", yorumSirada: "AI commentary is queued: another commentary is being generated…", yorumHazirlaniyor: "AI commentary is being prepared…",
      yorumSure: function (t) { return "It may take a few minutes on this server" + (t ? " (last measurement ≈ " + (t >= 90 ? Math.round(t / 60) + " min" : Math.round(t) + " s") + ")" : "") + ". You can read the report below."; },
      yorumIste: "Also request the AI commentary", yorumIsteNot: "It takes a few minutes on this server; the report can be read without waiting. You can also add it after the report is ready.",
      yorumOtomatik: "On this server the AI commentary is added to every analysis automatically (it may take a few minutes).",
      yorumTekrar: "Try again",
      yorumEkle: "Add AI commentary", yorumEkleNot: "The rule-based report is ready. If you like, the local AI model can also write a short management commentary; it takes a few minutes on this server.",
      yorumIptalEt: "Cancel commentary", yorumHazir: "AI commentary ready (at the end of the report)", yorumHata: "The AI commentary could not be produced", yorumIptal: "AI commentary cancelled", yorumOnbellek: "The earlier commentary for the same findings was reused.",
      kullanimHizli: function (u, s) { return "Rule-based analysis · " + u.arac + " data queries · " + u.bulgu + " findings" + (u.tur ? " · AI commentary · " + (u.girdi_token + u.cikti_token).toLocaleString("en-US") + " tokens" : "") + " · " + s + " s"; },
      hazirDegil: "The AI agent is currently disabled", eksik: "These settings are needed on the server", model: "Local model", mod: { takma: "Local network · pseudonymized", gercek: "This server · real names", sayi: "Numbers only" },
      soru: "Your question", soruIpucu: "What do you want to know? E.g. analyse this customer's risks in depth and give recommendations…",
      onerilenler: "Quick questions", calistir: "Start analysis", iptal: "Cancel", yeni: "New analysis",
      onMusteri: [
        "Analyse this customer's risks in depth; weigh the trend, CI concentration and open records together and give prioritised recommendations.",
        "Interpret the recent complaint and alarm trend. Is there a recurring fault or a deterioration?",
        "What should I pay attention to for this month's report? Give evidence."
      ],
      onPortfoy: [
        "Find the riskiest customers in the portfolio, rank them with reasons and suggest what to do in the first week.",
        "Assess the team load: who is overloaded and which customers should be rebalanced?",
        "Is there a common pattern among the early-warning customers?"
      ],
      calisiyor: "Agent is working", adimlar: "Agent steps", dusunce: "Thought", arac: "Tool", gecen: function (s) { return s + " s"; }, bekleniyor: "The agent is preparing its first step…",
      araclar: { portfoy_ozeti: "Portfolio summary", musteri_listesi: "Customer list", musteri_detayi: "Customer detail", kayit_trendi: "Record trend", ci_kirilimi: "CI breakdown",
        kategori_dagilimi: "Category breakdown", acik_kayitlar: "Open records", erken_uyari_listesi: "Early-warning list", ekip_yuku: "Team load", devre_performansi: "Circuit performance" },
      rapor: "Analysis report", kopyala: "Copy text", kopyalandi: "Copied", tamam: "Completed", hata: "The analysis could not be completed", iptalEdildi: "Analysis cancelled",
      kullanim: function (u, s) { return u.arac + " tool calls · " + u.tur + " rounds · " + (u.girdi_token + u.cikti_token).toLocaleString("en-US") + " tokens · " + s + " s"; },
      sinir: "The tool or time limit was reached; the report was written with the data at hand.",
      gecmis: "Past analyses", gecmisYok: "No analyses yet.", ac: "Open", yukleniyor: "Loading…", tekrar: "Retry",
      uyari: "This analysis is for the TAM's internal use; it is not text to send to the customer. Check the numbers against the source tool."
    }
  };
  var durum = null;

  function el(etiket, stil, metin) { var e = document.createElement(etiket); if (stil) e.style.cssText = stil; if (metin != null) e.textContent = metin; return e; }
  function csrf() { try { var m = document.cookie.match(/(?:^|;\s*)tamlife_csrf=([^;]+)/); return m ? decodeURIComponent(m[1]) : ""; } catch (e) { return ""; } }
  // Toptan / Baglantili Araclar kartlari Musteri Yonetimi'nden ayridir (sunucu app.musteri_alani): bu ekranlardayken analiz isteklerine X-Musteri-Alani gider
  // (src/lib/http.ts musteriAlaniBasligi ile ayni kural); yoksa bu kartlar icin analiz 'Musteri bulunamadi' (404) verirdi.
  function alanBasligi() {
    var modul = (window.location.hash || "").replace(/^#\/?/, "").split(/[?/]/)[0];
    return modul === "toptan" || modul === "baglantili" ? modul : "";
  }
  function istek(yontem, url, govde) {
    var h = { Accept: "application/json" };
    if (yontem !== "GET") h["X-CSRF-Token"] = csrf();
    if (alanBasligi() && url.indexOf("/api/v1/yz/analiz") === 0) h["X-Musteri-Alani"] = alanBasligi();
    if (govde !== undefined) h["Content-Type"] = "application/json";
    return fetch(url, { method: yontem, credentials: "same-origin", headers: h, body: govde === undefined ? undefined : JSON.stringify(govde) }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok) {
          var d = j && j.detail, msg = (d && (d.mesaj || (typeof d === "string" ? d : null))) || (j && (j.mesaj || (j.error && j.error.message))) || ("HTTP " + r.status);
          var e = new Error(msg); e.kod = r.status; throw e;
        }
        return j && j.data !== undefined ? j.data : j;
      });
    });
  }
  var DUGME = "display:inline-flex;align-items:center;gap:6px;min-height:36px;padding:0 16px;border-radius:8px;border:1px solid " + C.navy + ";background:" + C.navy + ";color:#fff;font-size:13px;font-weight:800;cursor:pointer";
  var DUGME2 = "display:inline-flex;align-items:center;min-height:32px;padding:0 12px;border-radius:8px;border:1px solid " + C.cizgi + ";background:#fff;color:" + C.navy + ";font-size:12px;font-weight:800;cursor:pointer";
  // Sunucu zamani UTC ve saat dilimsizdir ("2026-12-01T07:00:00"): 'Z' eklenmezse tarayici yerel saat sanip 3 saat kaydirirdi.
  function zamanMetni(z, dil) {
    if (!z) return "";
    var t = new Date(/Z$|[+-]\d\d:?\d\d$/.test(z) ? z : z + "Z");
    return isNaN(t.getTime()) ? "" : t.toLocaleString(dil === "en" ? "en-GB" : "tr-TR", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
  }
  function rozet(renk, zemin, metin) { return el("span", "display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:800;white-space:nowrap;color:" + renk + ";background:" + zemin + ";border:1px solid " + renk + "33", metin); }

  // --- hafif markdown (basliklar, madde imleri, kalin, kod); innerHTML kullanilmaz ----------------------------------------------------------
  function satirIci(ust, metin) {
    var parca = metin.split(/(\*\*[^*]+\*\*|`[^`]+`)/);
    parca.forEach(function (p) {
      if (!p) return;
      if (p.indexOf("**") === 0 && p.length > 4) ust.appendChild(el("strong", "font-weight:800;color:" + C.navy, p.slice(2, -2)));
      else if (p.charAt(0) === "`" && p.length > 2) ust.appendChild(el("code", "font-family:ui-monospace,Consolas,monospace;font-size:12px;background:" + C.zemin + ";border:1px solid " + C.cizgi + ";border-radius:4px;padding:0 4px", p.slice(1, -1)));
      else ust.appendChild(document.createTextNode(p));
    });
  }
  function markdown(metin) {
    var kok = el("div", "display:grid;gap:6px;font-size:14px;line-height:1.6;color:" + C.metin), liste = null;
    String(metin || "").split("\n").forEach(function (ham) {
      var s = ham.replace(/\s+$/, ""), mt;
      if (!s.trim()) { liste = null; return; }
      if ((mt = /^(#{1,4})\s+(.*)$/.exec(s))) {
        liste = null;
        kok.appendChild(el("h3", "margin:10px 0 0;padding-top:8px;border-top:1px solid " + C.cizgi + ";font-size:" + (mt[1].length === 1 ? "17px" : "15px") + ";font-weight:900;color:" + C.navy, mt[2]));
      } else if ((mt = /^\s*(?:[-*•]|\d+[.)])\s+(.*)$/.exec(s))) {
        if (!liste) { liste = el("ul", "margin:0;padding-left:20px;display:grid;gap:4px;list-style:disc"); kok.appendChild(liste); } // panelin stil sifirlamasi madde isaretini kaldirir
        var li = el("li", ""); satirIci(li, mt[1]); liste.appendChild(li);
      } else {
        liste = null;
        var p = el("p", "margin:0"); satirIci(p, s); kok.appendChild(p);
      }
    });
    return kok;
  }

  // --- cekmece ---------------------------------------------------------------------------------------------------------------------------
  var acik = null;
  // Calisan analiz / YZ yorumu varken kapatmak onay ister ve isi IPTAL eder: yoksa sunucuda tek yuvali model dakikalarca kimsenin izlemedigi bir yorumla mesgul kalir,
  // ayni kullanicinin yeni yorumu 'onceki yorum suruyor' hatasi alir ve cekmece yeniden acilinca iptal edecek yol kalmazdi. Kapandiysa true.
  function kapat() {
    if (!acik) return true;
    if (acik.suruyor() && !window.confirm(acik.onay)) return false;
    acik.kapat(); acik = null; return true;
  }

  function ac(secenek) {
    if (!kapat()) return;
    var dil = secenek && secenek.dil === "en" ? "en" : "tr", m = M[dil];
    var musteriId = secenek && secenek.musteriId != null ? secenek.musteriId : null, musteriAd = (secenek && secenek.musteriAd) || "";
    var d = { is: null, kapandi: false, zamanlayici: null, izSayisi: 0, iz: [], sonuc: null, kismi: null, imza: "", sureEl: null, gecmis: null, hata: "", yaziliSoru: "", yorumIste: false, sonSoru: "", yorumHata: "" };

    var perde = el("div", "position:fixed;inset:0;z-index:2147483000;background:rgba(15,23,42,.45);display:flex;justify-content:flex-end");
    var panel = el("aside", "width:min(760px,100vw);height:100%;background:#fff;box-shadow:-12px 0 32px rgba(0,0,0,.25);display:flex;flex-direction:column;font-family:inherit");
    panel.setAttribute("role", "dialog"); panel.setAttribute("aria-modal", "true"); panel.setAttribute("aria-label", m.baslik);
    var ust = el("div", "display:flex;align-items:flex-start;gap:12px;padding:16px 18px;background:" + C.navy + ";color:#fff");
    var baslikKutu = el("div", "flex:1;min-width:0");
    baslikKutu.appendChild(el("div", "font-size:17px;font-weight:900", m.baslik));
    baslikKutu.appendChild(el("div", "margin-top:2px;font-size:12px;font-weight:700;color:#cbd5e1", (musteriId != null ? m.musteriOdak + ": " + (musteriAd || "#" + musteriId) : m.portfoy)));
    var kb = el("button", "border:0;background:transparent;color:#fff;font-size:26px;line-height:1;cursor:pointer;padding:0 4px", "×"); kb.type = "button"; kb.setAttribute("aria-label", m.kapat); kb.onclick = kapat;
    ust.appendChild(baslikKutu); ust.appendChild(kb); panel.appendChild(ust);
    var govde = el("div", "flex:1;overflow:auto;padding:16px 18px;display:grid;gap:14px;align-content:start");
    panel.appendChild(govde); perde.appendChild(panel);
    // perdeye BASILARAK baslayan tiklama kapatir: raporda metin secerken fare panel disinda birakilirsa (mousedown panelde, mouseup perdede) cekmece kapanmaz
    var perdeBasladi = false;
    perde.addEventListener("mousedown", function (e) { perdeBasladi = e.target === perde; });
    perde.addEventListener("click", function (e) { var basladi = perdeBasladi; perdeBasladi = false; if (basladi && e.target === perde) kapat(); });
    function tus(e) { if (e.key === "Escape") kapat(); }
    document.addEventListener("keydown", tus);
    var oncekiKaydirma = document.body.style.overflow; document.body.style.overflow = "hidden";
    document.body.appendChild(perde);

    function durdur() { if (d.zamanlayici) { clearTimeout(d.zamanlayici); d.zamanlayici = null; } }
    function iptalEt(is) { if (is) istek("DELETE", "/api/v1/yz/analiz/" + is).catch(function () {}); }
    acik = {
      suruyor: function () { return !!(d.is && !d.sonuc); }, onay: m.kapatOnay,
      kapat: function () { d.kapandi = true; durdur(); if (d.is && !d.sonuc) iptalEt(d.is); document.removeEventListener("keydown", tus); document.body.style.overflow = oncekiKaydirma; if (perde.parentNode) perde.parentNode.removeChild(perde); }
    };

    function hizliMod() { return !(durum && durum.ajan_modu === "ajan"); } // durum gelmeden de hizli mod gibi cizilir (varsayilan)
    function durumKarti() {
      var k = el("div", "border:1px solid " + C.cizgi + ";border-radius:10px;padding:10px 12px;display:grid;gap:6px;background:" + C.zemin);
      var yorumsuz = hizliMod() && durum && durum.yorum_modu === "kapali"; // yonetici YZ yorumunu kapatmis: yorum eklenecekmis gibi aciklama / rozet gosterilmez
      k.appendChild(el("p", "margin:0;font-size:13px;line-height:1.5;color:" + C.ikincil, hizliMod() ? (yorumsuz ? m.aciklamaYorumsuz : m.aciklamaHizli) : m.aciklama));
      if (yorumsuz) return k;
      if (durum && durum.hazir) {
        var s = el("div", "display:flex;flex-wrap:wrap;gap:6px;align-items:center");
        s.appendChild(rozet(C.yesil, C.yesilZ, m.model + ": " + durum.model)); s.appendChild(rozet(C.navy, "#fff7d6", m.mod[durum.mod] || durum.mod));
        if (hizliMod() && durum.yonetilen) s.appendChild(rozet(C.mavi, C.maviZ, m.uygulamaBaslar));
        k.appendChild(s);
      } else if (durum) {
        // hizli modda model eksigi hata degil bilgidir (kural tabanli analiz calisir); ajan modunda analiz hic baslayamaz
        var bilgi = hizliMod(), renk = bilgi ? C.mavi : C.amber, zemin = bilgi ? C.maviZ : C.amberZ;
        var u = el("div", "padding:8px 10px;border-radius:8px;background:" + zemin + ";border:1px solid " + renk + "44;color:" + renk + ";font-size:12px;font-weight:700;line-height:1.5");
        u.textContent = (bilgi ? m.yorumKapali : m.hazirDegil + ". " + m.eksik) + ": " + (durum.eksik || []).join(", ");
        k.appendChild(u);
      }
      return k;
    }
    // Analizi baslatir. yorum: true / false (hizli mod, istege bagli model yorumu) ya da undefined (sunucu varsayilani). Hatada reddedilmis Promise doner.
    function baslat(q, yorum) {
      d.hata = ""; d.yorumHata = ""; d.sonSoru = q;
      var g = { soru: q, musteri_id: musteriId };
      if (yorum !== undefined) g.yorum = yorum;
      return istek("POST", "/api/v1/yz/analiz", g).then(function (r) {
        if (d.kapandi) { iptalEt(r.id); return; } // istek yoldayken cekmece kapatildi: baslayan is sahipsiz kalmasin
        d.is = r.id; d.iz = []; d.izSayisi = 0; d.sonuc = null; d.kismi = null; d.imza = ""; d.basladi = Date.now(); d.hatalar = 0; ciz(); yokla();
      });
    }
    function yorumSecenegi() { return hizliMod() && durum && durum.hazir && durum.yorum_modu === "istege_bagli"; }
    function soruFormu() {
      var f = el("div", "display:grid;gap:10px");
      var hizli = hizliMod(), etiket = hizli ? m.odak : m.soru;
      var ta = el("textarea", "width:100%;box-sizing:border-box;min-height:" + (hizli ? "64px" : "96px") + ";padding:10px 12px;border:1px solid " + C.cizgi + ";border-radius:10px;font:inherit;font-size:14px;line-height:1.5;color:" + C.metin + ";resize:vertical");
      ta.placeholder = hizli ? m.odakIpucu : m.soruIpucu; ta.value = d.yaziliSoru; ta.setAttribute("aria-label", etiket); ta.maxLength = 2000;
      ta.addEventListener("input", function () { d.yaziliSoru = ta.value; });
      f.appendChild(el("label", "font-size:12px;font-weight:800;color:" + C.ikincil, etiket)); f.appendChild(ta);
      var oneri = el("div", "display:grid;gap:6px");
      oneri.appendChild(el("div", "font-size:11px;font-weight:800;color:" + C.soluk + ";text-transform:uppercase", m.onerilenler));
      (hizli ? (musteriId != null ? m.odakMusteri : m.odakPortfoy) : (musteriId != null ? m.onMusteri : m.onPortfoy)).forEach(function (q) {
        var b = el("button", "text-align:left;padding:8px 10px;border:1px solid " + C.cizgi + ";border-radius:8px;background:#fff;color:" + C.navy + ";font-size:12.5px;font-weight:700;cursor:pointer;line-height:1.4", q);
        b.type = "button"; b.onclick = function () { ta.value = q; d.yaziliSoru = q; ta.focus(); }; oneri.appendChild(b);
      });
      f.appendChild(oneri);
      if (yorumSecenegi()) {
        // model yorumu bu sunucuda 5-8 dk surer ve islemciyi tutar: varsayilan KAPALI, kullanici isterse
        var yk = el("label", "display:flex;gap:8px;align-items:flex-start;padding:8px 10px;border:1px solid " + C.cizgi + ";border-radius:8px;background:#fff;cursor:pointer");
        var cb = el("input", "margin-top:3px;cursor:pointer"); cb.type = "checkbox"; cb.checked = !!d.yorumIste;
        cb.addEventListener("change", function () { d.yorumIste = cb.checked; });
        var yy = el("span", "display:grid;gap:2px;font-size:12.5px;font-weight:800;color:" + C.navy);
        yy.appendChild(document.createTextNode(m.yorumIste)); yy.appendChild(el("span", "font-size:11.5px;font-weight:600;color:" + C.ikincil, m.yorumIsteNot));
        yk.appendChild(cb); yk.appendChild(yy); f.appendChild(yk);
      } else if (hizli && durum && durum.hazir && durum.yorum_modu === "otomatik") f.appendChild(el("div", "font-size:12px;font-weight:600;color:" + C.ikincil, m.yorumOtomatik));
      var calistir = el("button", DUGME + ";justify-self:start", m.calistir); calistir.type = "button";
      calistir.disabled = !(durum && (hizli || durum.hazir)); if (calistir.disabled) calistir.style.opacity = ".5"; // hizli modda model olmadan da calisir
      calistir.onclick = function () {
        var q = (d.yaziliSoru || "").trim();
        if (!hizli && q.length < 5) { ta.focus(); return; } // ajan modunda soru gerekir; hizli modda odak notu istege baglidir
        calistir.disabled = true;
        baslat(q, yorumSecenegi() ? !!d.yorumIste : undefined).catch(function (e) { d.hata = e.message; ciz(); }); // yorum alani gonderilmezse sunucu varsayilani gecerli
      };
      f.appendChild(calistir);
      if (d.hata) f.appendChild(el("div", "padding:8px 10px;border-radius:8px;background:" + C.kirmiziZ + ";color:" + C.kirmizi + ";font-size:13px;font-weight:700", d.hata));
      return f;
    }
    function izKarti(i) {
      var satir = el("div", "display:flex;gap:8px;align-items:flex-start;padding:6px 0;border-bottom:1px solid " + C.zemin + ";font-size:12.5px;line-height:1.45");
      if (i.tur === "dusunce") {
        satir.appendChild(rozet(C.mavi, C.maviZ, m.dusunce));
        satir.appendChild(el("span", "flex:1;color:" + C.ikincil + ";font-style:italic", i.metin));
      } else {
        satir.appendChild(rozet(i.hata ? C.kirmizi : C.navy, i.hata ? C.kirmiziZ : "#fff7d6", m.araclar[i.arac] || i.arac));
        var ic = el("span", "flex:1;color:" + C.ikincil + ";word-break:break-word", (i.girdi && i.girdi !== "{}" ? i.girdi + " → " : "") + i.sonuc);
        satir.appendChild(ic); satir.appendChild(el("span", "color:" + C.soluk + ";font-family:ui-monospace,Consolas,monospace;font-size:11px", i.ms + " ms"));
      }
      return satir;
    }
    function izBolumu(bos) {
      var k = el("div", "border:1px solid " + C.cizgi + ";border-radius:10px;padding:10px 12px");
      k.appendChild(el("div", "font-size:12px;font-weight:900;color:" + C.navy + ";margin-bottom:4px", m.adimlar + " (" + d.iz.length + ")"));
      if (!d.iz.length) k.appendChild(el("div", "font-size:12.5px;color:" + C.soluk, m.bekleniyor));
      d.iz.forEach(function (i) { k.appendChild(izKarti(i)); });
      return k;
    }
    // Hizli mod: model yorumunun durumu (sirada / hazirlaniyor / hazir / hata / iptal). 'kapali' icin bant yok (durum karti anlatir). bitti: iptal dugmesi yok.
    function yorumBandi(r, bitti) {
      var st = r.yorum_durumu, renk = C.mavi, zemin = C.maviZ, metin = "", alt = "";
      if (st === "sirada") metin = m.yorumSirada;
      else if (st === "bekliyor") { metin = m.yorumHazirlaniyor; alt = m.yorumSure(r.yorum_tahmin_sn); }
      else if (st === "hazir") { renk = C.yesil; zemin = C.yesilZ; metin = m.yorumHazir; alt = r.kullanim && r.kullanim.onbellek ? m.yorumOnbellek : ""; }
      else if (st === "hata") { renk = C.amber; zemin = C.amberZ; metin = m.yorumHata + (r.yorum_hata ? ": " + r.yorum_hata : ""); }
      else if (st === "iptal") { renk = C.amber; zemin = C.amberZ; metin = m.yorumIptal; }
      else if (st === "istenmedi") return bitti && durum && durum.hazir ? yorumEkleKutusu() : null; // rapor okundu; yorum istenirse ayni analiz yorumla yeniden calisir
      else return null;
      var bekliyor = st === "sirada" || st === "bekliyor";
      var k = el("div", "display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:8px 10px;border-radius:8px;background:" + zemin + ";border:1px solid " + renk + "44;color:" + renk + ";font-size:12.5px;font-weight:700;line-height:1.45");
      var sol = el("div", "flex:1;min-width:200px;display:grid;gap:2px"), ust4 = el("div", "", metin);
      if (bekliyor && !bitti) {
        d.sureEl = el("span", "margin-left:8px;font-family:ui-monospace,Consolas,monospace;font-size:11.5px;font-weight:700", m.gecen(Math.round(st === "bekliyor" ? r.yorum_gecen_sn : r.gecen_sn)));
        ust4.appendChild(d.sureEl);
      }
      sol.appendChild(ust4);
      if (alt) sol.appendChild(el("div", "font-size:11.5px;font-weight:600;color:" + C.ikincil, alt));
      k.appendChild(sol);
      if ((st === "hata" || st === "iptal") && bitti && durum && durum.hazir && durum.yorum_modu !== "kapali") {
        // yorum alinamadi / iptal: rapor duruyor; kullanici ayni analizi yorumla yeniden isteyebilir (sira dolu, onceki yorum suruyor ... durumlari icin)
        var tekrar = el("button", DUGME2, m.yorumTekrar); tekrar.type = "button";
        tekrar.onclick = function () { tekrar.disabled = true; baslat(d.sonSoru || "", true).catch(function (e) { d.yorumHata = e.message; ciz(); }); };
        k.appendChild(tekrar);
        if (d.yorumHata) k.appendChild(el("div", "flex-basis:100%;font-size:12px;font-weight:700;color:" + C.kirmizi, d.yorumHata));
      }
      if (bekliyor && !bitti) {
        var ib2 = el("button", DUGME2, m.yorumIptalEt); ib2.type = "button";
        ib2.onclick = function () { ib2.disabled = true; istek("DELETE", "/api/v1/yz/analiz/" + d.is).catch(function () {}); };
        k.appendChild(ib2);
      }
      return k;
    }
    // Yorum istenmemis bir analizin ustunde: "YZ yorumu ekle". Kural tabanli analiz 1-3 sn'de yeniden calisir, model yorumu eklenir (veri guncel kalir).
    function yorumEkleKutusu() {
      var k = el("div", "display:flex;flex-wrap:wrap;align-items:center;gap:10px;padding:10px 12px;border:1px solid " + C.cizgi + ";border-radius:10px;background:" + C.zemin);
      k.appendChild(el("div", "flex:1;min-width:200px;font-size:12.5px;font-weight:600;color:" + C.ikincil, m.yorumEkleNot));
      var b = el("button", DUGME, m.yorumEkle); b.type = "button";
      b.onclick = function () { b.disabled = true; baslat(d.sonSoru || "", true).catch(function (e) { d.yorumHata = e.message; ciz(); }); };
      k.appendChild(b);
      if (d.yorumHata) k.appendChild(el("div", "flex-basis:100%;padding:8px 10px;border-radius:8px;background:" + C.kirmiziZ + ";color:" + C.kirmizi + ";font-size:12.5px;font-weight:700", d.yorumHata));
      return k;
    }
    function izDetay() {
      var det = el("details", "border:1px solid " + C.cizgi + ";border-radius:10px;padding:10px 12px");
      det.appendChild(el("summary", "cursor:pointer;font-size:13px;font-weight:900;color:" + C.navy, m.adimlar + " (" + d.iz.length + ")"));
      d.iz.forEach(function (i) { det.appendChild(izKarti(i)); });
      return det;
    }
    function raporBolumu(s, kismi) {
      var k = el("div", "display:grid;gap:10px");
      var ust2 = el("div", "display:flex;flex-wrap:wrap;align-items:center;gap:8px");
      ust2.appendChild(el("h2", "margin:0;font-size:15px;font-weight:900;color:" + C.navy, m.rapor));
      ust2.appendChild(kismi ? rozet(C.yesil, C.yesilZ, m.kuralHazir) : s.durum === "tamam" ? rozet(C.yesil, C.yesilZ, m.tamam) : s.durum === "iptal" ? rozet(C.amber, C.amberZ, m.iptalEdildi) : rozet(C.kirmizi, C.kirmiziZ, m.hata));
      if (s.yanit) {
        var kb2 = el("button", DUGME2 + ";margin-left:auto", m.kopyala); kb2.type = "button";
        kb2.onclick = function () { try { navigator.clipboard.writeText(s.yanit).then(function () { kb2.textContent = m.kopyalandi; }); } catch (e) { /* pano yok */ } };
        ust2.appendChild(kb2);
      }
      k.appendChild(ust2);
      d.sureEl = null; var bant = yorumBandi(s, !kismi); if (bant) k.appendChild(bant);
      if (s.yanit) { var kutu = el("div", "border:1px solid " + C.cizgi + ";border-radius:10px;padding:14px 16px;background:#fff"); kutu.appendChild(markdown(s.yanit)); k.appendChild(kutu); }
      if (s.hata && (!s.yanit || s.durum === "hata")) k.appendChild(el("div", "padding:10px 12px;border-radius:8px;background:" + C.kirmiziZ + ";color:" + C.kirmizi + ";font-size:13px;font-weight:700", s.hata)); // rapor okunabilirken de hatanin nedeni yazilir
      var u = s.kullanim || {};
      if (!kismi && u.mod === "hizli") k.appendChild(el("div", "font-size:11.5px;font-weight:700;color:" + C.soluk, m.kullanimHizli(u, s.gecen_sn != null ? s.gecen_sn : s.sure_sn)));
      else if (!kismi && u.arac != null) k.appendChild(el("div", "font-size:11.5px;font-weight:700;color:" + C.soluk, m.kullanim(u, s.gecen_sn != null ? s.gecen_sn : s.sure_sn) + (u.durdu === "sinir" ? " · " + m.sinir : "")));
      k.appendChild(el("div", "font-size:11.5px;font-weight:700;color:" + C.soluk, m.uyari));
      return k;
    }
    function gecmisBolumu() {
      var k = el("details", "border:1px solid " + C.cizgi + ";border-radius:10px;padding:10px 12px");
      k.appendChild(el("summary", "cursor:pointer;font-size:13px;font-weight:900;color:" + C.navy, m.gecmis));
      var ic = el("div", "display:grid;gap:4px;margin-top:8px");
      k.addEventListener("toggle", function () {
        if (!k.open) return; // her acilista yeniden getirilir: bolum form her cizildiginde yeniden kurulur, onbellekli liste bos kutuya yazilmazdi; liste de taze kalir
        ic.textContent = m.yukleniyor;
        istek("GET", "/api/v1/yz/gecmis?adet=15").then(function (r) {
          d.gecmis = r.analizler; ic.textContent = "";
          if (!d.gecmis.length) ic.appendChild(el("div", "font-size:12.5px;color:" + C.soluk, m.gecmisYok));
          d.gecmis.forEach(function (a) {
            var s = el("div", "display:flex;gap:8px;align-items:center;font-size:12.5px;padding:4px 0;border-bottom:1px solid " + C.zemin);
            var etiket = el("span", "flex:1;min-width:0;display:grid;gap:1px;color:" + C.ikincil);
            etiket.appendChild(el("span", "overflow:hidden;text-overflow:ellipsis;white-space:nowrap", a.soru || (a.musteri_id != null ? "#" + a.musteri_id : m.portfoy)));
            var zaman = zamanMetni(a.zaman, dil); if (zaman) etiket.appendChild(el("span", "font-size:11px;color:" + C.soluk, zaman));
            s.appendChild(etiket);
            s.appendChild(rozet(a.durum === "tamam" ? C.yesil : C.amber, a.durum === "tamam" ? C.yesilZ : C.amberZ, a.durum));
            var b = el("button", DUGME2, m.ac); b.type = "button";
            // kayitta hata metni de 'yanit' alanindadir (rapor kutusunda gorunur): hata alani bos, ayrica kirmizi kutu cizilmez
            b.onclick = function () { istek("GET", "/api/v1/yz/gecmis/" + a.id).then(function (g) { d.iz = g.iz || []; d.sonuc = { durum: g.durum, yanit: g.yanit, hata: "", kullanim: g.kullanim, sure_sn: g.sure_sn }; d.is = null; ciz(); }); };
            s.appendChild(b); ic.appendChild(s);
          });
        }).catch(function (e) { ic.textContent = e.message; });
      });
      k.appendChild(ic);
      return k;
    }
    function ciz() {
      govde.textContent = "";
      govde.appendChild(durumKarti());
      var calisiyor = d.is && !d.sonuc;
      if (calisiyor && d.kismi && d.kismi.yanit) {
        // hizli mod: kural tabanli rapor hazir, model yorumu hala suruyor -> rapor okunur, ust bantta yorum ilerlemesi
        govde.appendChild(raporBolumu(d.kismi, true));
        if (d.iz.length) govde.appendChild(izDetay());
      } else if (calisiyor) {
        d.sureEl = null;
        var ust3 = el("div", "display:flex;align-items:center;gap:10px");
        ust3.appendChild(rozet(C.mavi, C.maviZ, m.calisiyor + "…"));
        var sure = el("span", "font-size:12px;font-weight:700;color:" + C.soluk, m.gecen(Math.round((Date.now() - d.basladi) / 1000)));
        ust3.appendChild(sure);
        var ib = el("button", DUGME2 + ";margin-left:auto", m.iptal); ib.type = "button";
        ib.onclick = function () { istek("DELETE", "/api/v1/yz/analiz/" + d.is).catch(function () {}); };
        ust3.appendChild(ib); govde.appendChild(ust3);
        govde.appendChild(izBolumu());
      } else if (d.sonuc) {
        govde.appendChild(raporBolumu(d.sonuc));
        if (d.iz.length) govde.appendChild(izDetay());
        var yeni = el("button", DUGME2 + ";justify-self:start", m.yeni); yeni.type = "button";
        yeni.onclick = function () { d.is = null; d.sonuc = null; d.kismi = null; d.imza = ""; d.iz = []; d.yaziliSoru = ""; ciz(); }; govde.appendChild(yeni);
      } else {
        govde.appendChild(soruFormu());
        govde.appendChild(gecmisBolumu());
      }
    }
    function yokla() {
      if (d.kapandi || !d.is) return;
      istek("GET", "/api/v1/yz/analiz/" + d.is + "?ilk=" + d.izSayisi).then(function (r) {
        if (d.kapandi) return;
        d.hatalar = 0; // basarili yoklama ardisik hata sayacini sifirlar
        r.iz.forEach(function (i) { d.iz.push(i); }); d.izSayisi = r.iz_sayisi;
        if (r.durum === "calisiyor") {
          if (r.yanit) {
            // hizli mod: rapor okunurken ekran her turda yeniden cizilmez (secili metin kaybolmasin); yalniz durum degisince cizilir, gecen sure yerinde guncellenir
            d.kismi = r;
            var imza = r.iz_sayisi + "|" + r.yorum_durumu + "|" + r.yanit.length + "|" + (r.yorum_hata || "");
            if (imza !== d.imza) { d.imza = imza; ciz(); }
            else if (d.sureEl) d.sureEl.textContent = m.gecen(Math.round(r.yorum_durumu === "bekliyor" ? r.yorum_gecen_sn : r.gecen_sn));
          } else ciz();
          d.zamanlayici = setTimeout(yokla, r.yanit ? 2500 : 1200);
        } else { d.sonuc = r; d.sonuc.hata = r.hata; d.kismi = null; ciz(); }
      }).catch(function (e) {
        if (d.kapandi) return;
        // gecici ag kesintisi / vekil 5xx tek basina raporu silip izlemeyi bitirmesin (yorum 10 dk surebilir, yuzlerce yoklama olur): 3 ardisik hatada vazgec; is sunucuda surer
        d.hatalar = (d.hatalar || 0) + 1;
        if (d.hatalar < 3 && e.kod !== 404 && e.kod !== 403 && e.kod !== 401) { d.zamanlayici = setTimeout(yokla, 3000); return; }
        var rapor = d.kismi && d.kismi.yanit ? d.kismi.yanit : "";
        d.sonuc = { durum: "hata", yanit: rapor, hata: e.message, kullanim: {} }; d.kismi = null; ciz();
      });
    }
    ciz();
    istek("GET", "/api/v1/yz/durum").then(function (r) { durum = r; if (!d.kapandi && !d.is && !d.sonuc) ciz(); }).catch(function (e) { d.hata = e.message; if (!d.kapandi) ciz(); });
  }
  window.TamlifeYz = { ac: ac, kapat: kapat };
})();

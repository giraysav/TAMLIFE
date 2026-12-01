/*! TAMLIFE (c) 2026 Giray Sav - Tum haklari saklidir. Izinsiz kopyalanamaz, dagitilamaz. */
/* Telif satiri + PROJE EKIBI karti (2026-11-29). Giris ekrani ve yan menu alt bilgisindeki [data-tl-telif] isaretli ogeyi iki ORTALI satir olarak doldurur:
     "© TAMLife 2026 · Giray Sav"
     "TEAM-TAM at Turkcell Superonline · Tüm hakları saklıdır."
   "TAMLife 2026" TAMLIFE@turkcell.com.tr adresine mailto baglantisidir (uzerine gelince alt cizgi + el imleci; tiklayinca posta istemcisi acilir);
   "Turkcell Superonline" https://superonline.net/kurumsal adresine baglidir (yeni sekme).
   "TEAM-TAM" uzerine gelince (klavye odagi ya da dokunma ile de) proje ekibi, rolleri ve "Panel tasarimi tamamen yapay zeka ile, Turkcell SAKA
   platformu kullanilarak gelistirilmistir" notu gosterilir; "Turkcell SAKA" https://saka.turkcell.com.tr adresine baglidir. Ogeler panelin buyuk harf kuralindan (src/lib/buyuk-harf.ts) data-harf-koru ile muaftir: marka
   yazimi, e-posta adresi ve Turkce karakterli adlar yazildigi gibi gorunur (kuraldan vazgecmek icin yalniz o ozniteligi kaldirmak yeter).
   React'tan bagimsiz: sonradan eklenen isaretli ogeler izlenir, dil (html lang) degisince yeniden doldurulur. Ekip bilgisi yalniz bu dosyadadir. */
(function () {
  "use strict";
  var C = { derin: "#0b1f4d", kart: "#12306e", cizgi: "#2f56b3", sari: "#ffc72c", soluk: "#c7d2fe" };
  // Ekip: gorselin sirasi (ust satir 2, alt satir 3 kutu). Roller gorseldeki gibi Ingilizce ve buyuk harftir.
  var EKIP = [
    [{ rol: "FULL-STACK DESIGNER", ad: ["Giray Sav"] }, { rol: "ARCHITECTURE", ad: ["Ömer Murat Arık"] }],
    [{ rol: "PROJECT LEAD", ad: ["Kaan Üstün"] }, { rol: "UX / UI TEST", ad: ["Berat Kağan Koçak", "Tolga Avtan"] }, { rol: "QA & PERF.", ad: ["Sevil Yenihan Kazar"] }]
  ];
  var M = {
    // yz: [onceki metin, BAGLANTI metni, sonraki metin]; ortadaki parca SAKA_ADRESI'ne baglanir
    tr: { ekip: "Proje ekibi", haklar: "Tüm hakları saklıdır.", yz: ["Panel tasarımı tamamen yapay zekâ ile, ", "Turkcell SAKA", " platformu kullanılarak geliştirilmiştir."], ipucu: "Proje ekibini göster", eposta: "E-posta gönder: " + "TAMLIFE@turkcell.com.tr" },
    en: { ekip: "Project team", haklar: "All rights reserved.", yz: ["The panel design was developed entirely with AI, using the ", "Turkcell SAKA", " platform."], ipucu: "Show the project team", eposta: "Send e-mail: " + "TAMLIFE@turkcell.com.tr" }
  };
  var MARKA = "TAMLife 2026", KISI = "Giray Sav", ANAHTAR = "TEAM-TAM", KURUM = "Turkcell Superonline";
  var EPOSTA = "TAMLIFE@turkcell.com.tr", SAKA_ADRESI = "https://saka.turkcell.com.tr", SUPERONLINE_ADRESI = "https://superonline.net/kurumsal";

  function dil() { return document.documentElement.lang === "en" ? "en" : "tr"; }
  function el(etiket, stil, metin) { var e = document.createElement(etiket); if (stil) e.style.cssText = stil; if (metin != null) e.textContent = metin; return e; }
  // Baglanti. Varsayilan gorunum duz metindir; uzerine gelince (ya da klavye odagiyla) alt cizgi belirir, imlec el olur -> tiklanabilir oldugu anlasilir.
  // s.disSekme: yeni sekmede ac; s.kalici: alt cizgi hep acik (koyu kart icinde); s.renk; s.kalin; s.ipucu: fare uzerinde acilan ipucu.
  function baglanti(metin, href, s) {
    s = s || {};
    var a = el("a", "color:" + (s.renk || "inherit") + ";cursor:pointer;white-space:nowrap;outline:none;border-radius:2px;text-underline-offset:2px;text-decoration:" + (s.kalici ? "underline" : "none") + (s.kalin ? ";font-weight:900" : ""), metin);
    a.href = href;
    if (s.disSekme) { a.target = "_blank"; a.rel = "noopener noreferrer"; } // yeni sekme: panel oturumu acik kalir, sayfa kaynak bilgisi gitmez
    if (s.ipucu) a.title = s.ipucu;
    a.addEventListener("mouseenter", function () { a.style.textDecoration = "underline"; });
    a.addEventListener("mouseleave", function () { if (!s.kalici && document.activeElement !== a) a.style.textDecoration = "none"; });
    a.addEventListener("focus", function () { a.style.textDecoration = "underline"; a.style.boxShadow = "0 0 0 2px " + C.sari; });
    a.addEventListener("blur", function () { a.style.boxShadow = "none"; if (!s.kalici) a.style.textDecoration = "none"; });
    return a;
  }
  function satir(...parcalar) {
    var s = el("span", "display:block;text-align:center");
    parcalar.forEach(function (p) { s.appendChild(typeof p === "string" ? document.createTextNode(p) : p); });
    return s;
  }

  // --- ekip karti (tek ornek, govdeye sabit konumlu: yan menunun tasma / kirpmasindan etkilenmez) ------------------------------------------------
  var kart = null, acikBag = null, gizleZamani = null;
  function kartiKur(m) {
    var k = el("div", "position:fixed;left:0;top:0;z-index:2147483600;width:min(440px,calc(100vw - 16px));box-sizing:border-box;padding:14px 14px 12px;border-radius:14px;" +
      "background:" + C.derin + ";color:#fff;border:1px solid " + C.cizgi + ";box-shadow:0 18px 40px rgba(0,0,0,.45);text-align:center;line-height:1.35;font-family:inherit;" +
      "text-transform:none;letter-spacing:normal;font-weight:400;visibility:hidden");
    k.id = "tl-ekip-karti"; k.setAttribute("role", "dialog"); k.setAttribute("aria-label", ANAHTAR + " · " + m.ekip); k.setAttribute("data-harf-koru", "1");
    k.appendChild(el("div", "font-size:13px;font-weight:900;color:" + C.sari + ";letter-spacing:.04em", ANAHTAR + " · " + m.ekip));
    var kurum = el("div", "margin-top:2px;font-size:11px;font-weight:700;color:" + C.soluk);
    kurum.appendChild(baglanti(KURUM, SUPERONLINE_ADRESI, { disSekme: true, kalici: true, renk: C.soluk }));
    k.appendChild(kurum);
    EKIP.forEach(function (satir) {
      var s = el("div", "display:flex;flex-wrap:wrap;justify-content:center;gap:8px;margin-top:8px");
      satir.forEach(function (u) {
        var kutu = el("div", "flex:1 1 118px;min-width:118px;box-sizing:border-box;padding:8px 8px 9px;border-radius:10px;background:" + C.kart + ";border:1px solid " + C.cizgi);
        kutu.appendChild(el("div", "font-size:10.5px;font-weight:900;color:" + C.sari + ";letter-spacing:.03em", u.rol));
        u.ad.forEach(function (a) { kutu.appendChild(el("div", "margin-top:4px;font-size:12.5px;font-weight:700;color:#fff", a)); });
        s.appendChild(kutu);
      });
      k.appendChild(s);
    });
    var not = el("div", "margin-top:10px;padding-top:8px;border-top:1px solid " + C.cizgi + ";font-size:11.5px;font-weight:600;color:" + C.soluk);
    not.appendChild(document.createTextNode(m.yz[0]));
    not.appendChild(baglanti(m.yz[1], SAKA_ADRESI, { disSekme: true, kalici: true, renk: C.sari, kalin: true }));
    not.appendChild(document.createTextNode(m.yz[2]));
    k.appendChild(not);
    k.addEventListener("mouseenter", iptalGizle); k.addEventListener("mouseleave", planlaGizle);
    return k;
  }
  function konumla(bag) {
    var r = bag.getBoundingClientRect(), w = kart.offsetWidth, h = kart.offsetHeight, vw = window.innerWidth, vh = window.innerHeight;
    var sol = Math.max(8, Math.min(r.left + r.width / 2 - w / 2, vw - w - 8));
    var ust = r.top - h - 10;
    if (ust < 8) ust = Math.max(8, Math.min(r.bottom + 10, vh - h - 8)); // yukarida yer yoksa asagiya
    kart.style.left = Math.round(sol) + "px"; kart.style.top = Math.round(ust) + "px";
  }
  function goster(bag) {
    iptalGizle();
    if (acikBag === bag && kart && kart.parentNode) return;
    gizle();
    kart = kartiKur(M[dil()]);
    document.body.appendChild(kart);
    konumla(bag);
    kart.style.visibility = "visible";
    acikBag = bag; bag.setAttribute("aria-expanded", "true"); bag.setAttribute("aria-controls", "tl-ekip-karti");
  }
  function gizle() {
    iptalGizle();
    if (kart && kart.parentNode) kart.parentNode.removeChild(kart);
    if (acikBag) acikBag.setAttribute("aria-expanded", "false");
    kart = null; acikBag = null;
  }
  function iptalGizle() { if (gizleZamani) { clearTimeout(gizleZamani); gizleZamani = null; } }
  function planlaGizle() { iptalGizle(); gizleZamani = setTimeout(gizle, 180); } // imlec ile karta gecmeye zaman tanir
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") gizle(); });
  document.addEventListener("pointerdown", function (e) { if (acikBag && !(kart && kart.contains(e.target)) && !acikBag.contains(e.target)) gizle(); });
  window.addEventListener("resize", gizle);
  window.addEventListener("scroll", gizle, true);

  // --- telif satiri ---------------------------------------------------------------------------------------------------------------------------
  function doldur(p) {
    var d = dil(), m = M[d];
    gizle();
    p.textContent = "";
    var bag = el("span", "cursor:help;font-weight:900;border-bottom:1px dotted currentColor;outline:none;white-space:nowrap", ANAHTAR);
    bag.tabIndex = 0; bag.setAttribute("role", "button"); bag.setAttribute("aria-haspopup", "dialog"); bag.setAttribute("aria-expanded", "false"); bag.setAttribute("aria-label", m.ipucu);
    bag.addEventListener("mouseenter", function () { goster(bag); });
    bag.addEventListener("mouseleave", planlaGizle);
    bag.addEventListener("focus", function () { bag.style.boxShadow = "0 0 0 2px " + C.sari; goster(bag); });
    bag.addEventListener("blur", function () { bag.style.boxShadow = "none"; planlaGizle(); });
    bag.addEventListener("click", function (e) { e.preventDefault(); e.stopPropagation(); if (acikBag === bag && kart && kart.parentNode) gizle(); else goster(bag); });
    bag.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); if (acikBag === bag && kart && kart.parentNode) gizle(); else goster(bag); } });
    // iki ortali satir: "© TAMLife 2026 · Giray Sav" / "TEAM-TAM at Turkcell Superonline · Tüm hakları saklıdır."
    p.appendChild(satir("© ", baglanti(MARKA, "mailto:" + EPOSTA, { ipucu: m.eposta }), " · " + KISI));
    p.appendChild(satir(bag, " at ", baglanti(KURUM, SUPERONLINE_ADRESI, { disSekme: true }), " · " + m.haklar));
    p.setAttribute("data-tl-hazir", d);
  }
  function tara() {
    var d = dil(), liste = document.querySelectorAll("[data-tl-telif]");
    for (var i = 0; i < liste.length; i++) if (liste[i].getAttribute("data-tl-hazir") !== d) doldur(liste[i]);
  }
  var plan = 0;
  function planla() { if (plan) return; plan = window.requestAnimationFrame(function () { plan = 0; tara(); }); }
  function baslat() {
    tara();
    new MutationObserver(planla).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ["lang"] });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", baslat); else baslat();
  window.TamlifeTelif = { ekip: EKIP, tara: tara };
})();

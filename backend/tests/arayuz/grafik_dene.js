/* Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAMLIFE paneli - izinsiz kopyalanamaz, dagitilamaz. */
// rapor-trafik.js'i Node'da yukler; verilen /rapor/trafik verisiyle devreSecenek + gorseller akisini calistirir (echarts sahte).
// Kullanim: node grafik_dene.js <rapor-trafik.js> <veri.json> [tuval]
//   tuval: bos = tuval yok (genislik() karakter sayisiyla tahmin eder); "genis" / "dar" = sahte 2B baglam, measureText hep 1000 / 1 px
//   (tarayicidaki olcum yolu: sigmayan tepe satiri kuculur, sigan kuculmez).
// Cikti (JSON): {"paneller": [...], "metinler": [grafikteki tum yazilar], "basliklar": [rapordaki gorsel basligi], "ort": [{"metin", "font"}] (id "kutu-ort-<n>"), "tepe": [{"metin", "deger_font", "etiket_font", "deger_fill", "etiket_fill"}],
//   "kutular": [{"top", "yukseklik", "fill", "satirlar": [{"top", "punto", "metin"}]}], "idler": [...], "seri": n, "gorsel": n, "hata": "..."}
// ort / tepe: ozet kutucuklarindaki ortalama ve "<deger> / Maks" satirlari (id "kutu-ort-<n>" / "kutu-tepe-<n>"); testler gorunurlugunu (kalin, buyuk punto, koyu renk) ve
// sigmasini denetler. kutular: kutu dikdortgeni ve icindeki metin satirlari (ust uste binme / tasma denetimi).
const fs = require("fs");
const vm = require("vm");
const [, , betikYolu, veriYolu, tuval = ""] = process.argv;
const veri = JSON.parse(fs.readFileSync(veriYolu, "utf8"));
const window = {};
const tuvalBaglami = { font: "", measureText: () => ({ width: tuval === "genis" ? 1000 : 1 }) };
const document = {
  currentScript: { src: "http://x/rapor-trafik.js" },
  createElement: (etiket) => (etiket === "canvas" && tuval ? { getContext: () => tuvalBaglami } : { style: {}, appendChild() {}, setAttribute() {} }),
  head: { appendChild() {} },
};
const ctx = { window, document, console, URL, Promise, setTimeout, clearTimeout, Math, Date, JSON, Object, Array, isFinite, Number, String };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(betikYolu, "utf8"), ctx);
const T = window.TamlifeTrafik;
const sonuc = { paneller: [], metinler: [], basliklar: [], ort: [], tepe: [], kutular: [], idler: [], seri: 0, gorsel: 0, hata: "" };
try {
  const s = T.devreSecenek(veri.devreler[0], veri.aralik, veri.ayar, "tr");
  if (s) {
    sonuc.seri = s.series.length;
    sonuc.paneller = s.graphic.filter((g) => !g.id && g.style && g.style.font && g.style.font.startsWith("800 13px")).map((g) => g.style.text);
    sonuc.metinler = s.graphic.filter((g) => g.type === "text").map((g) => g.style.text);
    sonuc.ort = s.graphic.filter((g) => g.id && g.id.startsWith("kutu-ort-")).map((g) => ({ metin: g.style.text, font: g.style.font }));
    sonuc.tepe = s.graphic.filter((g) => g.id && g.id.startsWith("kutu-tepe-")).map((g) => ({
      metin: g.style.text.replace(/\{e\|([^}]*)\}/, "$1"), deger_font: g.style.font, etiket_font: g.style.rich.e.font,
      deger_fill: g.style.fill, etiket_fill: g.style.rich.e.fill,
    }));
    sonuc.idler = s.graphic.filter((g) => g.id).map((g) => g.id);
    sonuc.kutular = s.graphic.filter((g) => g.type === "rect").map((r) => ({
      top: r.top, yukseklik: r.shape.height, fill: r.style.fill,
      satirlar: s.graphic
        .filter((g) => g.type === "text" && g.left >= r.left && g.left < r.left + r.shape.width && g.top >= r.top && g.top < r.top + r.shape.height)
        .map((g) => ({ top: g.top, punto: Number(/(\d+(?:\.\d+)?)px/.exec(g.style.font)[1]), metin: g.style.text })),
    }));
  }
} catch (e) {
  sonuc.hata = String(e && e.message ? e.message : e);
}
window.echarts = { init: () => ({ setOption() {}, getDataURL: () => "data:image/png;base64,AAA", dispose() {} }) };
T.gorseller(async () => veri, "/x", "tr").then((r) => {
  sonuc.gorsel = r.length;
  sonuc.basliklar = r.map((x) => x.baslik);
  process.stdout.write(JSON.stringify(sonuc));
});

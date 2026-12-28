import json
import os
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request

GIST_ID = os.environ["GIST_ID"]
GIST_TOKEN = os.environ["GIST_TOKEN"]
TARGET_FILE = os.environ.get("GIST_FILENAME", "ozlu_soz.txt")
DUSUNURLER_FILE = os.environ.get("DUSUNURLER_FILE", "ünlü_düşünür_listesi.txt")
HEDEF_SOZ_SAYISI = int(os.environ.get("HEDEF_SOZ_SAYISI", "50"))
SAYFA_BASI_LIMIT = int(os.environ.get("SAYFA_BASI_LIMIT", "2"))
BATCH_BOYUTU = 10
KAYNAK_KALIBI = re.compile(
    r"(?:,\s*|\s*[-–—]\s*|\s*\(\s*|\s*\[\s*)"
    r"(?:s\.\s*\d+|ss\.\s*\d+|sayfa\s*\d+|baskı|basım|yayınları|yayın\s*evi|"
    r"yayınevi|çev\.|çeviren|ed\.|editör|cilt|isbn)",
    re.IGNORECASE,
)
HEADERS = {
    "User-Agent": "mesBox-WikiquoteBot/1.1 (https://github.com/sedatelcivan-dot/mesbox-content)"
}


def http_get_json(url: str, max_retries: int = 3) -> dict:
    delay = 2.5
    for attempt in range(max_retries):
        req = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < max_retries - 1:
                retry_after = e.headers.get("Retry-After")
                wait = min(float(retry_after), 20.0) if retry_after and retry_after.isdigit() else delay
                print(f"429 alindi, {wait:.1f}s bekleniyor...", flush=True)
                time.sleep(wait)
                delay = min(delay * 1.8, 20.0)
                continue
            raise RuntimeError(f"Vikisoz HTTP {e.code}: {e.reason}") from e


def gist_guncelle(icerik: str) -> None:
    url = f"https://api.github.com/gists/{GIST_ID}"
    payload = json.dumps({"files": {TARGET_FILE: {"content": icerik}}}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        method="PATCH",
        headers={
            "Authorization": f"Bearer {GIST_TOKEN}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "mesBox-WikiquoteBot/1.1",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status not in (200, 201):
                raise RuntimeError(f"Gist HTTP {resp.status}")
    except urllib.error.HTTPError as e:
        detay = e.read().decode("utf-8", errors="replace")[:200]
        raise RuntimeError(f"Gist HTTP {e.code}: {detay}") from e


def dusunurleri_yukle(dosya_yolu: str) -> list[str]:
    if not os.path.exists(dosya_yolu):
        raise FileNotFoundError(f"Dusunur listesi bulunamadi: {dosya_yolu}")
    isimler = []
    gorulen = set()
    with open(dosya_yolu, "r", encoding="utf-8") as f:
        for raw in f:
            isim = raw.strip()
            if not isim or isim.startswith("#"):
                continue
            key = isim.lower()
            if key not in gorulen:
                gorulen.add(key)
                isimler.append(isim)
    return isimler


def aday_basliklar(isim: str) -> list[str]:
    adaylar = [isim]
    m = re.match(r"^(.+?)\s*\((.+?)\)$", isim)
    if m:
        ana, parantez = m.group(1).strip(), m.group(2).strip()
        adaylar.extend([f"{parantez} {ana}".strip(), ana])
    return adaylar


def vikisoz_ara(isim: str) -> str | None:
    q = urllib.parse.quote(isim)
    data = http_get_json(
        f"https://tr.wikiquote.org/w/api.php"
        f"?action=query&list=search&srsearch={q}&srnamespace=0&srlimit=1&format=json"
    )
    results = data.get("query", {}).get("search", [])
    if results:
        return results[0].get("title", "").strip() or None
    return None


def wikitext_soz_cikar(wikitext: str, yazar_adi: str, gorulen: set[str], limit: int) -> list[str]:
    bulunan = []
    for raw_line in wikitext.splitlines():
        line = raw_line.strip()
        if not line.startswith("* ") or line.startswith("**"):
            continue

        icerik = line.lstrip("*").strip()
        # Kaynak şablonlarını ve ref etiketlerini temizle
        icerik = re.sub(r"<ref[^>]*>.*?</ref>|<ref[^/]*/>", "", icerik, flags=re.IGNORECASE | re.DOTALL)
        icerik = re.sub(r"\{\{[^{}]*\}\}", "", icerik)
        icerik = re.sub(r"<[^>]+>|'{2,}", "", icerik)
        icerik = re.sub(r"\[\[([^\]|]+\|)?([^\]]+)\]\]", r"\2", icerik)

        # Satır sonundaki kaynak/künye parantezlerini veya eklerini kırp
        icerik = re.sub(r"\s*[\(\[][^)\]]{0,140}[\)\]]\s*$", "", icerik).strip()
        eslesme = KAYNAK_KALIBI.search(icerik)
        if eslesme:
            icerik = icerik[: eslesme.start()].strip()

        temiz = re.sub(r"\s+", " ", icerik).strip(" -–—\"'“”«».,;:")
        if not (15 <= len(temiz) <= 220):
            continue

        low = temiz.lower()
        if low.startswith(("kaynak", "kategori:", "dosya:", "http", "bkz", "ayrıca bakınız")):
            continue
        if low not in gorulen:
            gorulen.add(low)
            bulunan.append(f"{temiz} - {yazar_adi}")
            if len(bulunan) >= limit:
                break
    return bulunan
    


def sayfalari_cek(basliklar: list[str]) -> dict[str, tuple[str, str]]:
    """Dondurur: {aranan_baslik_lower: (gercek_baslik, wikitext)}"""
    encoded = urllib.parse.quote("|".join(basliklar), safe="|")
    data = http_get_json(
        f"https://tr.wikiquote.org/w/api.php"
        f"?action=query&titles={encoded}&redirects=1"
        f"&prop=revisions&rvprop=content&rvslots=main&format=json"
    )
    query = data.get("query", {})
    yonlendirmeler = {
        r["from"].lower(): r["to"].lower()
        for r in query.get("redirects", [])
    }
    normalizeler = {
        n["from"].lower(): n["to"].lower()
        for n in query.get("normalized", [])
    }

    sayfa_by_lower = {}
    for page in query.get("pages", {}).values():
        if "missing" in page:
            continue
        title = page.get("title", "").strip()
        revs = page.get("revisions", [])
        if title and revs:
            text = revs[0].get("slots", {}).get("main", {}).get("*", "")
            if text:
                sayfa_by_lower[title.lower()] = (title, text)

    sonuc = {}
    for b in basliklar:
        cur = b.lower()
        cur = normalizeler.get(cur, cur)
        cur = yonlendirmeler.get(cur, cur)
        if cur in sayfa_by_lower:
            sonuc[b.lower()] = sayfa_by_lower[cur]
    return sonuc


def main():
    try:
        dusunurler = dusunurleri_yukle(DUSUNURLER_FILE)
        random.shuffle(dusunurler)

        sozler = []
        gorulen = set()

        for i in range(0, len(dusunurler), BATCH_BOYUTU):
            if len(sozler) >= HEDEF_SOZ_SAYISI:
                break
            grup = dusunurler[i : i + BATCH_BOYUTU]
            baslik_haritasi = {isim: aday_basliklar(isim) for isim in grup}
            tum_adaylar = list(dict.fromkeys(b for lst in baslik_haritasi.values() for b in lst))

            bulunan_sayfalar = sayfalari_cek(tum_adaylar)
            time.sleep(1.0)

            for isim in grup:
                if len(sozler) >= HEDEF_SOZ_SAYISI:
                    break
                eslesen = None
                for aday in baslik_haritasi[isim]:
                    if aday.lower() in bulunan_sayfalar:
                        eslesen = bulunan_sayfalar[aday.lower()]
                        break

                if eslesen is None:
                    arama_baslik = vikisoz_ara(isim)
                    time.sleep(0.6)
                    if arama_baslik:
                        ek_sayfa = sayfalari_cek([arama_baslik])
                        eslesen = ek_sayfa.get(arama_baslik.lower())
                        time.sleep(0.6)

                if eslesen is None:
                    continue

                _, wikitext = eslesen
                kalan = min(SAYFA_BASI_LIMIT, HEDEF_SOZ_SAYISI - len(sozler))
                yeni_sozler = wikitext_soz_cikar(wikitext, isim, gorulen, kalan)
                sozler.extend(yeni_sozler)

        if not sozler:
            raise RuntimeError("Listedeki dusunurler icin Vikisoz'den gecerli ozlu soz toplanamadi.")

        gist_guncelle("\n".join(sozler) + "\n")
        print(f"{len(sozler)} adet ozlu soz {TARGET_FILE} dosyasina yazildi.", flush=True)
    except Exception as e:
        print(f"Hata: {type(e).__name__}: {e}", flush=True)
        raise


if __name__ == "__main__":
    main()

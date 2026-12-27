# ==============================================================================
# Betik: update_ozlu_soz.py
#
# Ozellikler:
# - Vikisoz entegrasyonu: tr.wikiquote.org API uzerinden rastgele baslik ve
#   alinti satirlari toplar.
# - Ozlu soz odakli filtre: Kaynakca/dis baglanti/eser listesi bolumlerini
#   atlar; soz olmayan meta/not/baglanti satirlarini eler.
# - Hiz siniri ve verimlilik: Toplu baslik cekimi (rnlimit=10), sayfa basina
#   en fazla 2 gecerli alinti, HTTP 429 durumunda Retry-After / geri cekilme.
# - Bicim: "Soz - Kisi/Kaynak" (15-220 kr) olarak kaydeder; tekrarlanan
#   sozleri eler.
# - Gist guncelleme: GIST_ID ve GIST_TOKEN ile PATCH atip hedef dosyayi
#   (varsayilan: ozlu_soz.txt) gunceller.
#
# Calisma Sekli:
# 1. Ortam degiskenlerini okur (GIST_ID, GIST_TOKEN, GIST_FILENAME).
# 2. En fazla 8 turda rastgele baslik ve revizyon iceriklerini ceker.
# 3. Bolum basliklarini izleyerek yalnizca ozlu soz adaylarini toplar.
# 4. Gist'teki hedef dosyayi gunceller ve yazilan adedi loglar.
# ==============================================================================

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

GIST_ID = os.environ["GIST_ID"]
GIST_TOKEN = os.environ["GIST_TOKEN"]
TARGET_FILE = os.environ.get("GIST_FILENAME", "ozlu_soz.txt")
HEDEF_SOZ_SAYISI = 50
MAX_TUR = 8
SAYFA_BASI_LIMIT = 2

HEADERS = {
    "User-Agent": "mesBox-WikiquoteBot/1.0 (https://github.com/sedatelcivan-dot/mesbox-content)"
}

ATLANACAK_BOLUMLER = (
    "kaynak",
    "kaynakça",
    "referans",
    "dış bağlantı",
    "dis baglanti",
    "ayrıca bak",
    "ayrica bak",
    "eser",
    "bibliyograf",
    "filmografi",
    "diskografi",
    "biyografi",
    "hakkında",
    "notlar",
    "galeri",
)

ONCELIKLI_BOLUMLER = (
    "söz",
    "soz",
    "alıntı",
    "alinti",
    "özlü",
    "ozlu",
    "deyiş",
    "deyis",
)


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
                print(f"429 alindi, {wait:.1f}s bekleniyor...")
                time.sleep(wait)
                delay = min(delay * 1.8, 20.0)
                continue
            raise


def temizle_wikitext(satir: str) -> str:
    s = satir.lstrip("*").strip()
    s = re.sub(r"<ref[^>]*>.*?</ref>", "", s, flags=re.S)
    s = re.sub(r"<ref[^/]*/>", "", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"\{\{.*?\}\}", "", s)
    s = s.replace("'''", "").replace("''", "")

    def link_duzelt(m):
        icerik = m.group(1)
        return icerik.split("|")[-1] if "|" in icerik else icerik

    s = re.sub(r"\[\[([^\]]+)\]\]", link_duzelt, s)
    s = re.sub(r"\[https?://[^\s\]]+(?:\s+([^\]]+))?\]", lambda m: m.group(1) or "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def ozlu_soz_mu(temiz: str) -> bool:
    if len(temiz) < 15 or len(temiz) > 220:
        return False

    low = temiz.lower()
    if low.startswith((
        "kaynak",
        "kategori:",
        "dosya:",
        "şablon:",
        "sablon:",
        "vikisöz:",
        "vikisoz:",
        "http://",
        "https://",
        "isbn",
        "issn",
    )):
        return False

    if "http://" in low or "https://" in low or "www." in low:
        return False

    # Kitap/sayfa/yayin notu gibi gorunen kisa kayitlari ele
    if re.search(r"\b(s\.|sf\.|cilt|bölüm|bolum|sayı|sayi|yayınevi|yayinevi)\s*\d*", low):
        return False

    # En az iki kelime icersin
    if len(temiz.split()) < 3:
        return False

    return True


def sayfa_sozlerini_cikar(baslik: str, wikitext: str, limit: int) -> list[str]:
    bolum_adi = ""
    oncelikli_adaylar = []
    diger_adaylar = []

    for raw_line in wikitext.splitlines():
        line = raw_line.strip()

        # Bolum basligi kontrolu (== Baslik ==)
        m_baslik = re.match(r"^=+\s*(.+?)\s*=+$", line)
        if m_baslik:
            bolum_adi = m_baslik.group(1).strip().lower()
            continue

        if any(k in bolum_adi for k in ATLANACAK_BOLUMLER):
            continue

        if not line.startswith("* ") or line.startswith("**"):
            continue

        temiz = temizle_wikitext(line)
        if not ozlu_soz_mu(temiz):
            continue

        kayit = f"{temiz} - {baslik}"
        if any(k in bolum_adi for k in ONCELIKLI_BOLUMLER):
            oncelikli_adaylar.append(kayit)
        else:
            diger_adaylar.append(kayit)

    sonuc = oncelikli_adaylar[:limit]
    if len(sonuc) < limit:
        for aday in diger_adaylar:
            if aday not in sonuc:
                sonuc.append(aday)
                if len(sonuc) >= limit:
                    break
    return sonuc


def vikisoz_sozleri_topla() -> list[str]:
    sozler = []
    gorulen = set()

    for _ in range(MAX_TUR):
        if len(sozler) >= HEDEF_SOZ_SAYISI:
            break

        rand_data = http_get_json(
            "https://tr.wikiquote.org/w/api.php"
            "?action=query&list=random&rnnamespace=0&rnlimit=10&format=json"
        )
        pages = rand_data.get("query", {}).get("random", [])
        if not pages:
            time.sleep(1.5)
            continue

        basliklar = []
        for p in pages:
            t = p.get("title", "").strip()
            if t and not t.startswith("Liste"):
                basliklar.append(t.replace(" ", "_"))
        if not basliklar:
            continue

        time.sleep(1.0)
        encoded_titles = urllib.parse.quote("|".join(basliklar[:10]), safe="|")
        rev_data = http_get_json(
            f"https://tr.wikiquote.org/w/api.php"
            f"?action=query&titles={encoded_titles}"
            f"&prop=revisions&rvprop=content&rvslots=main&format=json"
        )

        page_map = rev_data.get("query", {}).get("pages", {})
        for page in page_map.values():
            if len(sozler) >= HEDEF_SOZ_SAYISI:
                break
            baslik = page.get("title", "").strip()
            revs = page.get("revisions", [])
            if not baslik or not revs:
                continue

            wikitext = revs[0].get("slots", {}).get("main", {}).get("*", "")
            if not wikitext:
                continue

            kalan = min(SAYFA_BASI_LIMIT, HEDEF_SOZ_SAYISI - len(sozler))
            adaylar = sayfa_sozlerini_cikar(baslik, wikitext, kalan)
            for kayit in adaylar:
                soz_kismi = kayit.rsplit(" - ", 1)[0].strip().lower()
                if soz_kismi not in gorulen:
                    gorulen.add(soz_kismi)
                    sozler.append(kayit)
                    if len(sozler) >= HEDEF_SOZ_SAYISI:
                        break

        time.sleep(1.2)

    return sozler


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
            "User-Agent": "mesBox-WikiquoteBot/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        if resp.status not in (200, 201):
            raise RuntimeError(f"Gist guncellenemedi: HTTP {resp.status}")


def main():
    sozler = vikisoz_sozleri_topla()
    if not sozler:
        raise RuntimeError("Vikisoz'den gecerli ozlu soz toplanamadi.")
    gist_guncelle("\n".join(sozler) + "\n")
    print(f"{len(sozler)} adet ozlu soz {TARGET_FILE} dosyasina yazildi.")


if __name__ == "__main__":
    main()
```[cite: 4]

### Kısa Not
#* Bazı sayfalarda sözlerin altında alt satır (`**`) olarak çeviri veya bağlam notu yer alabiliyor; bu sürüm o alt notları kasıtlı olarak dışarıda bırakır.
#* Çalıştırdıktan sonra Gist'teki `ozlu_soz.txt` satırlarına göz atıp istenmeyen bir kalıp görürseniz `ATLANACAK_BOLUMLER` veya `ozlu_soz_mu()` içine tek satır ekleyebiliriz.

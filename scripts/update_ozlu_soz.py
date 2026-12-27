# ==============================================================================
# Betik: update_ozlu_soz.py
#
# Ozellikler:
# - Vikisoz entegrasyonu: tr.wikiquote.org API uzerinden rastgele baslik ve
#   alinti satirlari toplar.
# - Hiz siniri yonetimi: Toplu baslik cekimi (rnlimit=10), bekleme sureleri ve
#   HTTP 429 durumunda ustel geri cekilme (backoff) / Retry-After destegi sunar.
# - Metin temizleme: HTML/ref etiketlerini, sablonlari ve wiki baglantilarini
#   temizleyerek "Soz - Kisi/Kaynak" biciminde (15-220 karakter) filtreler.
# - Tekrar engelleme: Ayni sozun tekrar eklenmesini onler ve varsayilan olarak
#   100 adet soz hedefler.
# - Gist guncelleme: GIST_ID ve GIST_TOKEN ortam degiskenleriyle PATCH istegi
#   atip yalnizca hedef dosyayi (varsayilan: ozlu_soz.txt) gunceller.
#
# Calisma Sekli:
# 1. GIST_ID, GIST_TOKEN ve istege bagli GIST_FILENAME degiskenlerini okur.
# 2. En fazla 15 turda rastgele sayfa basliklarini alir (Liste* basliklari
#    atlanir) ve revizyon iceriklerini ceker.
# 3. Wikitext satirlarini temizleyip gecerli alintilari sozler listesine ekler.
# 4. Liste bos degilse satirlari birlestirip GitHub Gist API'ye gonderir ve
#    yazilan soz sayisini konsola basar.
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
HEDEF_SOZ_SAYISI = 100

HEADERS = {
    "User-Agent": "mesBox-WikiquoteBot/1.0 (https://github.com/sedatelcivan-dot/mesbox-content)"
}


def http_get_json(url: str, max_retries: int = 4) -> dict:
    delay = 3.0
    for attempt in range(max_retries):
        req = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < max_retries - 1:
                retry_after = e.headers.get("Retry-After")
                wait = float(retry_after) if retry_after and retry_after.isdigit() else delay
                print(f"429 alindi, {wait:.1f}s bekleniyor...")
                time.sleep(wait)
                delay *= 2.0
                continue
            raise


def temizle_wikitext(satir: str) -> str:
    s = satir.lstrip("*").strip()
    s = re.sub(r"<ref[^>]*>.*?</ref>", "", s, flags=re.S)
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"\{\{.*?\}\}", "", s)
    s = s.replace("'''", "").replace("''", "")

    def link_duzelt(m):
        icerik = m.group(1)
        return icerik.split("|")[-1] if "|" in icerik else icerik

    s = re.sub(r"\[\[([^\]]+)\]\]", link_duzelt, s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def vikisoz_sozleri_topla() -> list[str]:
    sozler = []
    gorulen = set()

    for tur in range(15):
        if len(sozler) >= HEDEF_SOZ_SAYISI:
            break

        rand_data = http_get_json(
            "https://tr.wikiquote.org/w/api.php"
            "?action=query&list=random&rnnamespace=0&rnlimit=10&format=json"
        )
        pages = rand_data.get("query", {}).get("random", [])
        if not pages:
            time.sleep(2.0)
            continue

        basliklar = []
        for p in pages:
            t = p.get("title", "").strip()
            if t and not t.startswith("Liste"):
                basliklar.append(t.replace(" ", "_"))
        if not basliklar:
            continue

        time.sleep(1.5)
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

            for raw_line in wikitext.splitlines():
                line = raw_line.strip()
                if not line.startswith("* ") or line.startswith("**"):
                    continue

                temiz = temizle_wikitext(line)
                if len(temiz) < 15 or len(temiz) > 220:
                    continue
                if temiz.startswith(("Kaynak", "Kategori:", "Dosya:")):
                    continue

                anahtar = temiz.lower()
                if anahtar not in gorulen:
                    gorulen.add(anahtar)
                    sozler.append(f"{temiz} - {baslik}")
                    break

        time.sleep(2.0)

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
        raise RuntimeError("Vikisoz'den gecerli soz toplanamadi.")
    gist_guncelle("\n".join(sozler) + "\n")
    print(f"{len(sozler)} adet soz {TARGET_FILE} dosyasina yazildi.")


if __name__ == "__main__":
    main()

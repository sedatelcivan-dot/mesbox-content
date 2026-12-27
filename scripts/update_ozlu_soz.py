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
            "User-Agent": "mesBox-WikiquoteBot/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status not in (200, 201):
                raise RuntimeError(f"Gist HTTP {resp.status}")
    except urllib.error.HTTPError as e:
        detay = e.read().decode("utf-8", errors="replace")[:200]
        raise RuntimeError(f"Gist HTTP {e.code}: {detay}") from e


def main():
    try:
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
            basliklar = [
                p.get("title", "").strip().replace(" ", "_")
                for p in pages
                if p.get("title", "").strip() and not p.get("title", "").strip().startswith("Liste")
            ]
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
                eklenen = 0
                for raw_line in wikitext.splitlines():
                    line = raw_line.strip()
                    if not line.startswith("* ") or line.startswith("**"):
                        continue
                    temiz = re.sub(r"<[^>]+>|\{\{.*?\}\}|'{2,}", "", line.lstrip("*")).strip()
                    temiz = re.sub(r"\[\[([^\]|]+\|)?([^\]]+)\]\]", r"\2", temiz)
                    temiz = re.sub(r"\s+", " ", temiz).strip()
                    if 15 <= len(temiz) <= 220 and not temiz.lower().startswith(("kaynak", "kategori:", "dosya:", "http")):
                        anahtar = temiz.lower()
                        if anahtar not in gorulen:
                            gorulen.add(anahtar)
                            sozler.append(f"{temiz} - {baslik}")
                            eklenen += 1
                            if eklenen >= SAYFA_BASI_LIMIT or len(sozler) >= HEDEF_SOZ_SAYISI:
                                break
            time.sleep(1.2)

        if not sozler:
            raise RuntimeError("Vikisoz'den gecerli ozlu soz toplanamadi.")
        gist_guncelle("\n".join(sozler) + "\n")
        print(f"{len(sozler)} adet ozlu soz {TARGET_FILE} dosyasina yazildi.", flush=True)
    except Exception as e:
        print(f"Hata: {type(e).__name__}: {e}", flush=True)
        raise


if __name__ == "__main__":
    main()

import json
import os
import re
import urllib.parse
import urllib.request

GIST_ID = os.environ["GIST_ID"]
GIST_TOKEN = os.environ["GIST_TOKEN"]
TARGET_FILE = os.environ.get("GIST_FILENAME", "ozlu_soz.txt")
HEDEF_SOZ_SAYISI = 40

HEADERS = {"User-Agent": "mesBox-WikiquoteBot/1.0"}


def http_get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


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

    for _ in range(80):
        if len(sozler) >= HEDEF_SOZ_SAYISI:
            break

        rand_data = http_get_json(
            "https://tr.wikiquote.org/w/api.php"
            "?action=query&list=random&rnnamespace=0&rnlimit=1&format=json"
        )
        pages = rand_data.get("query", {}).get("random", [])
        if not pages:
            continue

        baslik = pages[0]["title"].strip()
        if not baslik or baslik.startswith("Liste"):
            continue

        encoded = urllib.parse.quote(baslik.replace(" ", "_"))
        rev_data = http_get_json(
            f"https://tr.wikiquote.org/w/api.php"
            f"?action=query&titles={encoded}&prop=revisions&rvprop=content&rvslots=main&format=json"
        )
        page_map = rev_data.get("query", {}).get("pages", {})
        page = next(iter(page_map.values()), {})
        revs = page.get("revisions", [])
        if not revs:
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

            kayit = f"{baslik}: {temiz}"
            if kayit not in gorulen:
                gorulen.add(kayit)
                sozler.append(kayit)
                break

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
            raise RuntimeError(f"Gist güncellenemedi: HTTP {resp.status}")


def main():
    sozler = vikisoz_sozleri_topla()
    if not sozler:
        raise RuntimeError("Vikisöz'den geçerli söz toplanamadı.")
    gist_guncelle("\n".join(sozler) + "\n")
    print(f"{len(sozler)} adet söz {TARGET_FILE} dosyasına yazıldı.")


if __name__ == "__main__":
    main()

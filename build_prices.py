# 시세 서버: 포켓몬 최신 팩의 카드 시세를 팩마다 파일 하나로 모은다.
# 앱은 카드마다 TCGdex 에 묻는 대신(팩당 5~15초) 이 파일 하나를 받는다.
#
#   python tool/build_prices.py [출력 폴더=prices] [언어판당 팩 수=60]
#
# GitHub Actions(.github/workflows/prices.yml)가 매일 돌려 GitHub Pages 로 올린다.
# 출력: <폴더>/pokemon/<ja|en>/<세트ID>.json  (앱 PackData 와 같은 형식)
#       <폴더>/pokemon/<ja|en>/index.json     ({"updated": ..., "sets": [세트ID, ...]})
#       <폴더>/pokemon/en/images.json         ({"updated": ..., "cards": {카드ID: TCGPlayer 이미지}})
# 시세 고르는 규칙은 앱 lib/tcgdex.dart bestPrice 와 같아야 한다.
import datetime, json, os, re, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "https://api.tcgdex.net/v2"
H = {"User-Agent": "card-price-scanner-prices/1.0"}


def get(path, tries=4):
    for i in range(tries):
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(BASE + path, headers=H), timeout=60).read())
        except Exception as e:
            if getattr(e, "code", 0) == 404:
                return None
            if i == tries - 1:
                raise
            time.sleep(3 * (i + 1))


def best_price(card):
    """lib/tcgdex.dart bestPrice 와 같은 규칙: TCGPlayer 시장가 최고값(USD), 없으면 Cardmarket 추세가 순(EUR)."""
    p = card.get("pricing") or {}
    tcg = [v["marketPrice"] for v in (p.get("tcgplayer") or {}).values()
           if isinstance(v, dict) and isinstance(v.get("marketPrice"), (int, float))]
    if tcg:
        return max(tcg), "USD"
    cm = p.get("cardmarket") or {}
    for k in ("trend", "trend-holo", "avg30", "avg30-holo", "avg", "avg-holo"):
        v = cm.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            return v, "EUR"
    return None


def pack(lang, sid):
    s = get(f"/{lang}/sets/{urllib.parse.quote(sid)}") or {}
    ids = [c["id"] for c in s.get("cards", [])]
    with ThreadPoolExecutor(8) as ex:
        details = list(ex.map(lambda i: get(f"/{lang}/cards/{urllib.parse.quote(i)}"), ids))
    cards = []
    for d in details:
        bp = d and best_price(d)
        if bp:
            cards.append({"id": d["id"], "name": d["name"], "localId": str(d["localId"]),
                          "image": d.get("image"), "amount": bp[0], "cur": bp[1]})
    return cards


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "prices"
    per_lang = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    for lang in ("ja", "en"):
        # 목록은 대체로 오래된 순이지만 새 팩이 중간에 끼기도 한다. 앱은 뒤에서 20개를 받으니 넉넉히 모은다
        sets = get(f"/{lang}/sets")[-per_lang:]
        d = os.path.join(out, "pokemon", lang)
        os.makedirs(d, exist_ok=True)
        done = []
        for s in sets:
            try:
                cards = pack(lang, s["id"])
            except Exception as e:  # 한 팩이 실패해도 나머지는 올린다
                print("실패", lang, s["id"], e)
                continue
            json.dump({"updated": now, "cards": cards},
                      open(os.path.join(d, s["id"] + ".json"), "w", encoding="utf-8"),
                      ensure_ascii=False, separators=(",", ":"))
            done.append(s["id"])
            print(lang, s["id"], len(cards), flush=True)
        json.dump({"updated": now, "sets": done}, open(os.path.join(d, "index.json"), "w"))
        if lang == "en":
            json.dump({"updated": now, "cards": en_images(sets)}, open(os.path.join(d, "images.json"), "w"),
                      separators=(",", ":"))


TCG = "https://tcgcsv.com/tcgplayer/3"


def tcg(path):
    r = urllib.request.Request(TCG + path, headers=H)
    return json.loads(urllib.request.urlopen(r, timeout=60).read())["results"]


def num_key(num, total=None):
    """'001/030' → (1, 30), 'TG01' → 'TG01' (tool/build_en.py 와 같은 규칙)"""
    m = re.fullmatch(r"0*(\d+)(?:/0*(\d+))?", num.strip())
    if not m:
        return num.strip().split("/")[0].upper()
    return (int(m.group(1)), int(m.group(2)) if m.group(2) else total)


def en_images(sets):
    """영문판 새 팩에서 TCGdex 에 이미지가 없는 카드 → TCGPlayer 이미지 (앱 assets/en.json 을 매일 보충)."""
    out = {}
    try:
        groups = tcg("/groups")
    except Exception as e:
        print("tcgcsv 실패", e)
        return out
    for s in sets:
        d = get(f"/en/sets/{urllib.parse.quote(s['id'])}") or {}
        missing = [c for c in d.get("cards", []) if not c.get("image")]
        abbr = ((d.get("abbreviation") or {}).get("official") or "").upper()
        cand = [g for g in groups if abbr and (g.get("abbreviation") or "").upper() == abbr]
        cand.sort(key=lambda g: not g["name"].lower().endswith(d.get("name", "").lower()))
        if not missing or not cand:
            continue
        total = (d.get("cardCount") or {}).get("official")
        by_num = {}
        for g in cand:
            for p in tcg(f"/{g['groupId']}/products"):
                n = next((e["value"] for e in p.get("extendedData", []) if e["name"] == "Number"), None)
                if n and p.get("imageUrl"):
                    by_num.setdefault(num_key(n, total), p["imageUrl"].replace("_200w.", "_400w."))
        for c in missing:
            if u := by_num.get(num_key(c["localId"], total)):
                out[c["id"]] = u
    print("영문 이미지 보충", len(out))
    return out


if __name__ == "__main__":
    main()

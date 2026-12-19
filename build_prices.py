# 시세 서버: 포켓몬 최신 팩의 카드 시세를 팩마다 파일 하나로 모은다.
# 앱은 카드마다 TCGdex 에 묻는 대신(팩당 5~15초) 이 파일 하나를 받는다.
#
#   python tool/build_prices.py [출력 폴더=prices] [언어판당 팩 수=60]
#
# GitHub Actions(.github/workflows/prices.yml)가 매일 돌려 GitHub Pages 로 올린다.
# 출력: <폴더>/pokemon/<ja|en>/<세트ID>.json  (앱 PackData 와 같은 형식)
#       <폴더>/pokemon/<ja|en>/index.json     ({"updated": ..., "sets": [세트ID, ...]})
#       <폴더>/pokemon/history.json           ({"days": [{"d": 날짜, "ja": 원, "en": 원, "onepiece": 원, "digimon": 원, "riftbound": 원}, ...]}
#                                             비싼 카드 100장 평균. 포켓몬 밖의 게임은 TCGPlayer(tcgcsv) 시장가)
#       <폴더>/hist/cardpids.json             ({tcgcsv 분류: [지수에 들어가는 카드의 TCGPlayer 상품번호]} 빠진 날 지수 채우기용)
#       <폴더>/pokemon/vending.json           ([{"name", "addr", "kind", "lat", "lng", ...}] 포켓몬 카드 자판기 위치)
#       <폴더>/pokemon/en/images.json         ({"updated": ..., "cards": {카드ID: TCGPlayer 이미지}})
# 시세 고르는 규칙은 앱 lib/tcgdex.dart bestPrice 와 같아야 한다.
import datetime, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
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


CARD_PIDS = {}  # tcgcsv 분류 → 지수에 들어가는 카드의 TCGPlayer 상품번호 (build_history.py 가 빠진 날 지수를 채울 때 쓴다)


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
        if bp and lang == "en":
            for v in ((d.get("pricing") or {}).get("tcgplayer") or {}).values():
                if isinstance(v, dict) and v.get("productId"):
                    CARD_PIDS.setdefault("3", set()).add(v["productId"])
        if bp:
            cards.append({"id": d["id"], "name": d["name"], "localId": str(d["localId"]),
                          "image": d.get("image"), "amount": bp[0], "cur": bp[1]})
    return cards


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "prices"
    per_lang = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    priced = {}  # 언어판별 오늘 모은 카드 전부 (시세 추이용)
    for lang in ("ja", "en"):
        # 목록은 대체로 오래된 순이지만 새 팩이 중간에 끼기도 한다. 앱은 뒤에서 20개를 받으니 넉넉히 모은다
        # 'tcgp' 시리즈 = 모바일 게임 TCG Pocket 의 디지털 카드 (시세 없음) → 빼야 실물 팩이 60개 안에 들어온다
        pocket = {s["id"] for s in (get(f"/{lang}/series/tcgp") or {}).get("sets", [])}
        sets = [s for s in get(f"/{lang}/sets") if s["id"] not in pocket][-per_lang:]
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
            priced.setdefault(lang, []).extend(cards)
            print(lang, s["id"], len(cards), flush=True)
        json.dump({"updated": now, "sets": done}, open(os.path.join(d, "index.json"), "w"))
        if lang == "en":
            json.dump({"updated": now, "cards": en_images(sets)}, open(os.path.join(d, "images.json"), "w"),
                      separators=(",", ":"))
    for game, cat in GAMES.items():
        try:
            priced[game] = [{"amount": v, "cur": "USD"} for v in tcg_card_prices(cat)]
        except Exception as e:  # 한 게임이 실패해도 나머지 기록은 남긴다
            print("실패", game, e)
    history(out, priced)
    os.makedirs(os.path.join(out, "hist"), exist_ok=True)
    json.dump({c: sorted(v) for c, v in CARD_PIDS.items()},
              open(os.path.join(out, "hist", "cardpids.json"), "w"), separators=(",", ":"))
    vending(out)


def history(out, priced):
    """시세 추이: 매일 언어판별 '비싼 카드 100장 원화 평균'을 history.json 에 하루 한 줄씩 쌓는다.
    Pages 는 매번 새로 배포되므로, 지금 올라가 있는 기록을 받아 오늘 값을 더해 다시 올린다."""
    url = os.environ.get("PAGES_URL", "").rstrip("/")
    days = []
    if url:
        try:
            r = urllib.request.urlopen(urllib.request.Request(url + "/pokemon/history.json", headers=H), timeout=60)
            days = json.loads(r.read())["days"]
        except urllib.error.HTTPError as e:
            if e.code != 404:  # 404 = 첫 실행. 그 밖의 실패에 빈 기록으로 덮어쓰면 기록이 사라진다
                raise
    rates = json.loads(urllib.request.urlopen("https://open.er-api.com/v6/latest/USD", timeout=60).read())["rates"]
    krw = {"USD": rates["KRW"], "EUR": rates["KRW"] / rates["EUR"]}
    kst = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date().isoformat()
    row = {"d": kst}
    for lang, cards in priced.items():
        top = sorted((c["amount"] * krw[c["cur"]] for c in cards), reverse=True)[:100]
        if top:
            row[lang] = round(sum(top) / len(top))
    days = [x for x in days if x["d"] != kst] + [row]  # 같은 날 다시 돌리면 덮어쓴다
    days = sorted(days, key=lambda x: x["d"])[-1100:]  # 3년 치
    json.dump({"days": days}, open(os.path.join(out, "pokemon", "history.json"), "w"), separators=(",", ":"))
    print("시세 추이", row)


# 공식 자판기 페이지(pokemonkorea.co.kr/card_vending_machine)가 지도에 불러오는 목록
VENDING = "https://calendar-1ut.pages.dev/scripts/venderlist.json"


def vending(out):
    """자판기 위치를 매일 받아 둔다. 실패하면 어제 올린 것을 그대로 다시 올린다 (Pages 는 매번 통째로 바뀐다)."""
    url = os.environ.get("PAGES_URL", "").rstrip("/")
    for src in (VENDING, url and url + "/pokemon/vending.json"):
        if not src:
            continue
        try:
            d = json.loads(urllib.request.urlopen(urllib.request.Request(src, headers=H), timeout=60).read())
            d = [x for x in d if x.get("name") and x.get("addr")]
            if d:
                json.dump(d, open(os.path.join(out, "pokemon", "vending.json"), "w", encoding="utf-8"),
                          ensure_ascii=False, separators=(",", ":"))
                print("자판기", len(d), src)
                return
        except Exception as e:
            print("자판기 실패", src, e)


TCG = "https://tcgcsv.com/tcgplayer/3"
GAMES = {"onepiece": 68, "digimon": 63, "riftbound": 89, "dragonball": 80}  # tcgcsv 분류 번호 (앱 assets/g_*.json 의 price.cat)


def tcg(path, base=TCG):
    r = urllib.request.Request(base + path, headers=H)
    return json.loads(urllib.request.urlopen(r, timeout=60).read())["results"]


def tcg_card_prices(cat):
    """한 게임의 모든 카드 시장가(USD, 카드마다 판본 중 최고값). 번호가 없는 상품(박스·팩)은 뺀다."""
    base = f"https://tcgcsv.com/tcgplayer/{cat}"

    def group(g):
        cards = {p["productId"] for p in tcg(f"/{g}/products", base)
                 if any(e["name"] == "Number" for e in p.get("extendedData", []))}
        best = {}
        for p in tcg(f"/{g}/prices", base):
            v = p.get("marketPrice")
            if p["productId"] in cards and isinstance(v, (int, float)) and v > 0:
                best[p["productId"]] = max(v, best.get(p["productId"], 0))
        CARD_PIDS.setdefault(str(cat), set()).update(cards)
        return list(best.values())

    with ThreadPoolExecutor(8) as ex:
        out = [v for vs in ex.map(group, [g["groupId"] for g in tcg("/groups", base)]) for v in vs]
    print("tcgcsv", cat, len(out))
    return out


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

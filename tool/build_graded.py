# 포켓몬 등급 카드 시세 (PSA·CGC·BGS 등): PokemonPriceTracker(포켓몬 카드 시세 서비스) API 무료 등급.
#
#   PPT_API_KEY=... python tool/build_graded.py <사이트 폴더=site> <상태 폴더=state> [기록 폴더=records]
#
# 무료 등급은 하루 100크레딧, 등급 시세를 함께 받으면 카드 한 장에 2크레딧 → 하루 45장만 받는다.
# 받을 카드: TCGPlayer 시세가 비싼 카드부터(영문판·일본판 번갈아). 아직 안 받은 카드 먼저, 다 받았으면 오래된 것부터 다시.
# 모은 것은 <기록 폴더>/graded.json 에 이어 쌓고(워크플로가 저장소에 매일 커밋), <사이트>/graded.json 으로 올린다.
# 카드: {"en:<카드ID>": {"n", "an": API 이름(영어 라벨 맞추기용), "no", "set", "i", "usd", "at": 받은 날,
#        "g": {"psa10": [달러, 거래 수, 마지막 거래일], "cgc9_5": [...], "bgs9_5": [...], ...}}}
# 등급 값: smartMarketPrice(최근 거래를 이상치 빼고 가중 평균) → 없으면 중앙값.
# 무료 등급은 상업적 이용 금지(광고·제휴 링크·유료 기능 없음)라 앱에도 그렇게 쓴다.
import datetime, glob, io, json, os, sys, time, urllib.error, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_popular import ASSETS, CACHE, load, series  # 같은 시세 보관
from build_records import latest

API = "https://www.pokemonpricetracker.com/api/v2/cards"
PER_DAY, POOL = 45, 400  # 하루 받을 장수, 언어판마다 후보(비싼 순)


def candidates(state):
    """[(키, 상품번호, 언어, 카드 정보)] 비싼 순, 영문판·일본판 번갈아."""
    s, _ = series(state)
    per = []
    for lang, cat in (("en", "3"), ("ja", "85")):
        data = load(os.path.join(ASSETS, f"{lang}.json"), {}) or {}
        m = latest(s.get(cat, {}))
        meta, sets = {}, {}
        for f in glob.glob(os.path.join(CACHE, f"tcgdex_{lang}_*.json")):
            j = load(f, {}) or {}
            if j.get("id"):
                sets[j["id"]] = j.get("name") or j["id"]
            for c in j.get("cards", []):
                meta[c["id"]] = c
        rows = []
        for cid, pid in data.get("pids", {}).items():
            mv = m.get(str(pid))
            if not mv:
                continue
            c = meta.get(cid, {})
            sid = cid.rsplit("-", 1)[0]
            img = data.get("cards", {}).get(cid) or (c["image"] + "/low.webp" if c.get("image") else "")
            rows.append((f"{lang}:{cid}", str(pid), lang, {
                "n": c.get("name") or cid, "no": c.get("localId", cid.rsplit("-", 1)[-1]),
                "set": sets.get(sid, sid), "i": img, "usd": mv[0]}))
        rows.sort(key=lambda r: -r[3]["usd"])
        per.append(rows[:POOL])
    out = []
    for i in range(max(map(len, per))):
        out += [rows[i] for rows in per if i < len(rows)]
    return out


def grades(card):
    g = {}
    for k, v in ((card.get("ebay") or {}).get("salesByGrade") or {}).items():
        p = (v.get("smartMarketPrice") or {}).get("price") or v.get("medianPrice")
        if p:
            g[k] = [round(p, 2), v.get("count") or 0, (v.get("lastSaleDate") or "")[:10]]
    return g


def fetch(key, pid, lang):
    url = f"{API}?tcgPlayerId={pid}&includeEbay=true&limit=1" + ("&language=japanese" if lang == "ja" else "")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}", "User-Agent": "card-price-scanner/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        left = int(r.headers.get("x-ratelimit-daily-remaining") or 99)
        d = json.load(r).get("data") or []
    return (d[0] if isinstance(d, list) and d else d if isinstance(d, dict) else None), left


def pick(cands, have, n):
    """안 받은 카드 먼저(비싼 순), 그다음 오래 전에 받은 것부터."""
    new = [c for c in cands if c[0] not in have]
    old = sorted((c for c in cands if c[0] in have), key=lambda c: have[c[0]].get("at", ""))
    return (new + old)[:n]


def main():
    site = sys.argv[1] if len(sys.argv) > 1 else "site"
    state = sys.argv[2] if len(sys.argv) > 2 else "state"
    keep = sys.argv[3] if len(sys.argv) > 3 else "records"
    key = os.environ.get("PPT_API_KEY")
    path = os.path.join(keep, "graded.json")
    store = load(path, {}) or {}
    cards = store.get("cards", {})
    today = datetime.date.today().isoformat()
    got = 0
    if not key:
        print("::warning::PPT_API_KEY 가 없어 등급 시세를 새로 받지 않는다")
    else:
        for k, pid, lang, info in pick(candidates(state), cards, PER_DAY):
            try:
                c, left = fetch(key, pid, lang)
            except urllib.error.HTTPError as e:
                print("등급 시세 실패", k, e.code)
                if e.code in (401, 403, 429):  # 키 문제·하루 한도 → 그만
                    break
                continue
            except Exception as e:
                print("등급 시세 실패", k, e)
                continue
            cards[k] = dict(info, an=(c or {}).get("name") or "", at=today, g=grades(c or {}))
            got += 1
            if left < 2:
                break
            time.sleep(1.1)  # 분당 60회 한도
    store = {"updated": datetime.datetime.now(datetime.timezone.utc).isoformat(),
             "src": "PokemonPriceTracker(포켓몬 카드 시세 서비스) · eBay 등 실거래", "cards": cards}
    os.makedirs(keep, exist_ok=True)
    os.makedirs(site, exist_ok=True)
    # 카드 한 줄씩: 저장소에서 날마다 바뀐 카드만 보이게
    body = ",\n".join(json.dumps(k, ensure_ascii=False) + ":" + json.dumps(v, ensure_ascii=False, separators=(",", ":"))
                      for k, v in sorted(cards.items()))
    text = '{"updated":%s,"src":%s,"cards":{\n%s\n}}\n' % (json.dumps(store["updated"]), json.dumps(store["src"], ensure_ascii=False), body)
    for p in (path, os.path.join(site, "graded.json")):
        io.open(p, "w", encoding="utf-8").write(text)
    print("등급 시세: 오늘", got, "장, 모은 카드", len(cards), "장, 등급 있는 카드", sum(1 for v in cards.values() if v["g"]))


if __name__ == "__main__":
    if sys.argv[1:] == ["test"]:
        c = {"ebay": {"salesByGrade": {"psa10": {"smartMarketPrice": {"price": 1002}, "medianPrice": 500, "count": 72, "lastSaleDate": "2026-11-15T00:00:00Z"},
                                       "bgs9": {"smartMarketPrice": None, "medianPrice": 39.99, "count": 1, "lastSaleDate": ""}}}}
        assert grades(c) == {"psa10": [1002, 72, "2026-11-15"], "bgs9": [39.99, 1, ""]}, grades(c)
        cands = [("a", "1", "en", {}), ("b", "2", "en", {}), ("c", "3", "en", {})]
        assert [x[0] for x in pick(cands, {"a": {"at": "2026-12-01"}, "c": {"at": "2026-11-01"}}, 3)] == ["b", "c", "a"]
        json.loads(json.dumps(grades({})))
        print("ok")
    else:
        main()

# 카드별 시세 그래프용 지난 시세를 만든다 (시세 서버, build_prices.py 다음에 돈다).
#
#   python tool/build_history.py <사이트 폴더=site> <상태 폴더=state>
#
# 1) TCGPlayer 시장가: tcgcsv 가 매일 공개하는 전체 시세 보관 파일(2024-02-08~, 하루 약 4MB, 7z)에서
#    포켓몬 영문(분류 3)·포켓몬 일본(85)·원피스(68)·디지몬(63)·리프트바운드(89) 상품 시세만 뽑는다.
#    최근 31일은 매일, 그 전은 보관 시작일까지 7일마다 한 점. 뽑은 결과는 <상태>/arch/<날짜>.json.gz 로 남겨 다음 날 다시 받지 않는다.
#    출력: <사이트>/hist/tcg/<분류>/<상품번호 % 256>.json  {"d": [날짜...], "p": {상품번호: [센트 또는 null, ...]}}
# 2) 포켓몬 일본·영문판(TCGdex 시세)과 원피스(optcgapi)는 날짜별 보관이 없어 오늘부터 매일 쌓는다.
#    <상태>/daily/<이름>.json.gz = {날짜: {카드ID: [값, 통화]}} 최대 400일.
#    출력: <사이트>/hist/pokemon/<ja|en>/<세트ID>.json, <사이트>/hist/onepiece/<세트 앞부분>.json
#          {"d": [...], "p": {카드ID: [값 또는 null, ...]}, "c": {카드ID: 통화}}
# 3) 서버가 못 돈 날의 홈 지수(pokemon/history.json)를 1)의 보관 시세로 채운다 (fill_index_gaps, 최근 31일 안).
# 앱 lib/price_history.dart 가 이 파일들을 읽는다.
import datetime, glob, gzip, io, json, os, shutil, sys, tempfile, time, urllib.request
from collections import defaultdict

H = {"User-Agent": "card-price-scanner-history/1.0"}
CATS = ("3", "63", "68", "85", "89", "80")  # 포켓몬 영문·디지몬·원피스·포켓몬 일본·리프트바운드·드래곤볼
FIRST = datetime.date(2024, 2, 8)  # tcgcsv 보관 시작일
SHARDS = 256


def get(url, tries=4, binary=False):
    for i in range(tries):
        try:
            b = urllib.request.urlopen(urllib.request.Request(url, headers=H), timeout=120).read()
            return b if binary else json.loads(b)
        except Exception as e:
            if getattr(e, "code", 0) == 404 or i == tries - 1:
                raise
            time.sleep(5 * (i + 1))


def wanted_dates(today):
    """최근 31일은 매일, 그 전은 7일마다 보관 시작일(2024-02-08)까지."""
    last = today - datetime.timedelta(days=1)  # 보관 파일은 지난날 것까지 있다
    out = {last - datetime.timedelta(days=i) for i in range(31)}
    out |= {last - datetime.timedelta(days=i) for i in range(31, (last - FIRST).days + 1, 7)}
    return sorted(d for d in out if d >= FIRST)


def summarize(day, state):
    """하루 보관 파일 → {분류: {상품번호: 최고 시장가(센트)}} (판본·포일 중 가장 높은 값, 앱 bestPrice 와 같은 규칙)."""
    p = os.path.join(state, "arch", f"{day}.json.gz")
    if os.path.exists(p):
        cached = json.load(gzip.open(p, "rt"))
        if all(c in cached for c in CATS):  # 분류가 새로 늘었으면 다시 뽑는다
            return cached
    import py7zr
    time.sleep(3)  # tcgcsv 가 몰아서 받으면 429 로 막는다
    blob = get(f"https://tcgcsv.com/archive/tcgplayer/prices-{day}.ppmd.7z", binary=True)
    tmp = tempfile.mkdtemp()
    try:
        with py7zr.SevenZipFile(io.BytesIO(blob)) as z:
            # 경로: <날짜>/<분류>/<그룹>/prices
            names = [n for n in z.getnames() if n.endswith("/prices") and n.split("/")[-3] in CATS]
            z.extract(path=tmp, targets=names)
        out = {c: {} for c in CATS}
        for n in names:
            cat = n.split("/")[-3]
            for r in json.load(open(os.path.join(tmp, n), encoding="utf-8")).get("results", []):
                v = r.get("marketPrice")
                if isinstance(v, (int, float)) and v > 0:
                    pid, cents = str(r["productId"]), round(v * 100)
                    out[cat][pid] = max(cents, out[cat].get(pid, 0))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(out, gzip.open(p, "wt"), separators=(",", ":"))
    return out


# 홈 지수(pokemon/history.json)의 열 → 그 지수와 같이 움직이는 tcgcsv 분류
INDEX_CATS = {"en": "3", "ja": "85", "onepiece": "68", "digimon": "63", "riftbound": "89", "dragonball": "80"}


def fill_index_gaps(site, arch, card_pids):
    """서버가 못 돈 날의 지수를 보관 시세로 채운다.
    지수(d) = 가까운 실제 기록일 r 의 지수 × [d 의 비싼 카드 100장 평균 ÷ r 의 평균] (둘 다 그 분류의 보관 시세).
    채운 값은 그 줄의 "est" 에 열 이름을 적어 실제 기록과 구분하고, 돌 때마다 다시 계산한다.
    arch: {날짜: {분류: {상품번호: 센트}}}, card_pids: {분류: 카드 상품번호 집합}."""
    p = os.path.join(site, "pokemon", "history.json")
    if not os.path.exists(p):
        return
    rows = {x["d"]: x for x in json.load(open(p))["days"]}
    if not rows:
        return
    first, last = (datetime.date.fromisoformat(d) for d in (min(rows), max(rows)))
    dates = [(first + datetime.timedelta(i)).isoformat() for i in range((last - first).days + 1)]
    cache = {}

    def basket(day, cat):
        if (day, cat) not in cache:
            s, ids = arch.get(day, {}).get(cat), card_pids.get(cat)
            top = sorted((v for pid, v in s.items() if pid in ids), reverse=True)[:100] if s and ids else []
            cache[day, cat] = sum(top) / len(top) if len(top) == 100 else None
        return cache[day, cat]

    filled = []
    for key, cat in INDEX_CATS.items():
        real = [d for d in rows if isinstance(rows[d].get(key), (int, float)) and key not in rows[d].get("est", [])]
        for d in dates:
            if d in real or not basket(d, cat):
                continue
            near = sorted(real, key=lambda r: abs((datetime.date.fromisoformat(r) - datetime.date.fromisoformat(d)).days))
            r = next((r for r in near if basket(r, cat)), None)
            if r:
                row = rows.setdefault(d, {"d": d})
                row[key] = round(rows[r][key] * basket(d, cat) / basket(r, cat))
                row["est"] = sorted(set(row.get("est", [])) | {key})
                filled.append(f"{d}:{key}")
    json.dump({"days": [rows[d] for d in sorted(rows)]}, open(p, "w"), separators=(",", ":"))
    print("지수 빠진 날 채움", len(filled), filled[:20])


def index_card_pids(site):
    """지수에 들어가는 카드 상품번호: build_prices.py 가 오늘 적어 둔 것 + 일본판(앱 데이터 ja.json 의 pids)."""
    out = {}
    p = os.path.join(site, "hist", "cardpids.json")
    if os.path.exists(p):
        out = {c: {str(x) for x in v} for c, v in json.load(open(p)).items()}
    url = os.environ.get("PAGES_URL", "").rstrip("/")
    if url:
        try:
            out["85"] = {str(x) for x in get(url + "/data/ja.json")["pids"].values()}
        except Exception as e:
            print("일본판 카드 상품번호 못 받음", e)
    return out


def tcg_history(site, state, today):
    days = []
    for d in wanted_dates(today):
        try:
            days.append((d.isoformat(), summarize(d.isoformat(), state)))
            print("보관 시세", d, flush=True)
        except Exception as e:  # 하루 빠져도 그래프는 이어진다
            print("보관 시세 실패", d, e, flush=True)
    for f in glob.glob(os.path.join(state, "arch", "*.json.gz")):  # 더는 안 쓰는 날짜는 지운다
        if os.path.basename(f)[:10] not in {d for d, _ in days}:
            os.remove(f)
    dates = [d for d, _ in days]
    for cat in CATS:
        shards = defaultdict(dict)
        pids = {pid for _, s in days for pid in s.get(cat, {})}
        for pid in pids:
            shards[int(pid) % SHARDS][pid] = [s.get(cat, {}).get(pid) for _, s in days]
        d = os.path.join(site, "hist", "tcg", cat)
        os.makedirs(d, exist_ok=True)
        for k, prices in shards.items():
            json.dump({"d": dates, "p": prices}, open(os.path.join(d, f"{k}.json"), "w"), separators=(",", ":"))
        print("TCGPlayer 지난 시세", cat, "상품", len(pids), "날짜", len(dates))
    return dict(days)


def daily(state, name, today_rows):
    """오늘 값(카드ID → [값, 통화])을 쌓은 기록에 더한다. 최대 400일."""
    p = os.path.join(state, "daily", f"{name}.json.gz")
    store = json.load(gzip.open(p, "rt")) if os.path.exists(p) else {}
    store[today_rows[0]] = today_rows[1]
    store = dict(sorted(store.items())[-400:])
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(store, gzip.open(p, "wt"), separators=(",", ":"))
    return store


def write_grouped(site, sub, store, group_of):
    dates = sorted(store)
    groups = defaultdict(set)
    for rows in store.values():
        for cid in rows:
            groups[group_of(cid)].add(cid)
    d = os.path.join(site, "hist", *sub)
    os.makedirs(d, exist_ok=True)
    for g, ids in groups.items():
        p = {cid: [(store[day].get(cid) or [None])[0] for day in dates] for cid in ids}
        c = {cid: next(store[day][cid][1] for day in reversed(dates) if cid in store[day]) for cid in ids}
        json.dump({"d": dates, "p": p, "c": c},
                  open(os.path.join(d, f"{g}.json"), "w", encoding="utf-8"), separators=(",", ":"))
    print("쌓인 시세", "/".join(sub), "날짜", len(dates), "묶음", len(groups))


def main():
    site = sys.argv[1] if len(sys.argv) > 1 else "site"
    state = sys.argv[2] if len(sys.argv) > 2 else "state"
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date()
    arch = tcg_history(site, state, today)
    try:
        fill_index_gaps(site, arch, index_card_pids(site))
    except Exception as e:  # 채우기가 실패해도 나머지 기록은 올린다
        print("지수 빠진 날 채우기 실패", e)

    # 포켓몬: build_prices.py 가 오늘 만든 팩 파일에서
    for lang in ("ja", "en"):
        rows = {}
        for f in glob.glob(os.path.join(site, "pokemon", lang, "*.json")):
            if os.path.basename(f) in ("index.json", "images.json"):
                continue
            for c in json.load(open(f, encoding="utf-8")).get("cards", []):
                rows[c["id"]] = [round(c["amount"], 2), c["cur"]]
        store = daily(state, f"pokemon_{lang}", (today.isoformat(), rows))
        write_grouped(site, ("pokemon", lang), store, lambda cid: cid[: cid.rindex("-")])

    # 원피스: optcgapi 전체 카드 시세 (카드 이미지 ID = 앱 OpCard.id)
    try:
        rows = {}
        for path in ("/allSetCards/", "/allSTCards/"):
            for c in get("https://optcgapi.com/api" + path):
                v = c.get("market_price")
                if isinstance(v, (int, float)) and v > 0:
                    rows[c.get("card_image_id") or c["card_set_id"]] = [v, "USD"]
        store = daily(state, "onepiece", (today.isoformat(), rows))
        write_grouped(site, ("onepiece",), store, lambda cid: cid.split("-")[0])
    except Exception as e:
        print("원피스 시세 쌓기 실패", e)


if __name__ == "__main__":
    main()

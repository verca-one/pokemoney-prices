# 원피스 카드게임 공식 사이트(한국·일본·영문)에서 카드 이름·이미지·팩 이름을 모아 assets/op.json 을 만든다.
# 번역하지 않고 각 공식 표기를 그대로 쓴다. 시세는 앱이 OPTCG API(TCGPlayer)에서 같은 카드 ID로 붙인다.
#
#   python tool/build_op.py
#
# 받은 페이지는 tool/.cache/op 에 저장해 다시 받지 않는다. 동시 3건으로만 받는다.
import html, io, json, os, re, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "tool", ".cache", "op")
os.makedirs(CACHE, exist_ok=True)
H = {"User-Agent": "Mozilla/5.0"}
KR = "https://onepiece-cardgame.kr"
JP = "https://www.onepiece-cardgame.com"
EN = "https://en.onepiece-cardgame.com"


def fetch(url, tries=4):
    for i in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=H), timeout=60).read().decode("utf-8", "replace")
        except Exception as e:
            if i == tries - 1 or getattr(e, "code", 0) == 404:
                raise
            time.sleep(2 * (i + 1))


def cached(name, make):
    p = os.path.join(CACHE, re.sub(r"[^0-9A-Za-z_.-]", "_", name) + ".json")
    if os.path.exists(p):
        return json.load(io.open(p, encoding="utf-8"))
    v = make()
    json.dump(v, io.open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return v


def code_of(text):
    """'[OPK-15] …' → 'OP-15', '…【EB-05】' → 'EB-05', '… [ST-29]' → 'ST-29'"""
    m = re.search(r"[\[【]\s*([A-Z]+)K?-(\d+)\s*[\]】]", text)
    if not m:
        return None
    p = m.group(1)
    if p.endswith("K") and p[:-1] in ("OP", "EB", "ST", "PRB"):
        p = p[:-1]
    return f"{p}-{m.group(2)}"


def codes_of(text):
    """영문판은 두 팩을 한 상품으로 낸다: '[OP15-EB04]' → ['OP-15', 'EB-04']"""
    m = re.search(r"\[([A-Z]+)(\d+)-([A-Z]+)(\d+)\]", text)
    if m:
        return [f"{m.group(1)}-{m.group(2)}", f"{m.group(3)}-{m.group(4)}"]
    c = code_of(text)
    return [c] if c else []


def short_name(text):
    """팩 이름에서 코드·종류 말을 뺀 부분."""
    t = html.unescape(re.sub(r"<[^>]+>", " ", text))
    t = re.sub(r"[\[【][^\]】]*[\]】]", "", t)
    t = re.sub(r"^\s*(부스터 팩|엑스트라 부스터 팩|프리미엄 부스터|스타트 덱|얼티밋 덱|ブースターパック|エクストラブースター|プレミアムブースター|スタートデッキ|アルティメットデッキ|"
               r"BOOSTER PACK|EXTRA BOOSTER|PREMIUM BOOSTER|STARTER DECK|ULTIMATE DECK)\s*", "", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip(" -")


# ── 한국: /cardlist.do?series=<팩 이름>&page=N (20장씩)
def kr_series():
    h = fetch(KR + "/cardlist.do")
    vals = re.findall(r'<option value="(\[[A-Z]+K?-\d+\][^"]+|【프로모션】)"', h)
    return list(dict.fromkeys(html.unescape(v) for v in vals))


def kr_cards(series):
    out, seen, page = [], set(), 0
    while True:
        q = urllib.parse.urlencode({"page": page, "size": 20, "series": series})
        h = fetch(f"{KR}/cardlist.do?{q}")
        items = re.findall(
            r'<img class="image" src="([^"]+)".*?class="cardNumber">\s*([^<\s]+).*?class="cardName">([^<]+)', h, re.S)
        new = [(n, html.unescape(nm).strip(), img) for img, n, nm in items if n not in seen]
        if not new:
            return out
        for n, nm, img in new:
            seen.add(n)
            out.append([n, nm, img])
        page += 1
        if page > 60:
            return out


# ── 일본·영문: /cardlist/?series=<숫자> (한 페이지에 팩 전체)
def series_opts(base):
    h = fetch(base + "/cardlist/")
    return [(v, html.unescape(t)) for v, t in re.findall(r'<option value="(\d+)"[^>]*>([^<]+)', h)]


def jp_cards(base, sid):
    h = fetch(f"{base}/cardlist/?series={sid}")
    out = []
    for cid, nm in re.findall(r'class="modalCol" id="([^"]+)".*?<div class="cardName">([^<]+)</div>', h, re.S):
        out.append([cid, html.unescape(nm).strip()])
    return out


def kr_products():
    """한국 제품 목록: [[팩 코드, 이미지 주소], ...] (12개씩, BOOSTERS·DECKS)."""
    out = []
    for kind in ("BOOSTERS", "DECKS"):
        for page in range(0, 30):
            h = fetch(f"{KR}/products.do?page={page}&size=12&extraValue={kind}")
            items = re.findall(r'<li>\s*<a href="products/view\.do\?brdno=\d+" class="img_wrap">\s*<img src="\.?([^"]+)".*?class="tit">([^<]+)</span>', h, re.S)
            if not items:
                break
            out += [[code_of(html.unescape(t)), KR + img] for img, t in items if code_of(html.unescape(t))]
    return out


def jp_products(base):
    """일본·영문 제품 목록: [[팩 코드, 이미지 주소], ...]"""
    out = []
    for sub in ("boosters", "decks"):
        for page in range(1, 15):
            h = fetch(f"{base}/products/?subcategory={sub}&page={page}")
            items = re.findall(r'data-src="([^"]+img_item[^"]*)".*?linkListColTitle">([^<]+)', h, re.S)
            if not items:
                break
            out += [[c, urllib.parse.urljoin(base + "/", img.split("?")[0])] for img, t in items for c in codes_of(html.unescape(t))]
    return out


def save_pack(lang, code, url):
    from PIL import Image
    d = os.path.join(ROOT, "assets", "op_packs")
    os.makedirs(d, exist_ok=True)
    fname = f"{lang}_{code}.webp"
    path = os.path.join(d, fname)
    if not os.path.exists(path):
        try:
            data = None
            for i in range(5):  # 주소 조회가 가끔 실패해서 다시 시도
                try:
                    data = urllib.request.urlopen(urllib.request.Request(url, headers=H), timeout=60).read()
                    break
                except Exception:
                    if i == 4:
                        raise
                    time.sleep(3 * (i + 1))
            im = Image.open(io.BytesIO(data)).convert("RGBA")
            im.thumbnail((256, 256))
            im.save(path, "WEBP", quality=82)
        except Exception as e:
            print("팩 이미지 실패", lang, code, e)
            return None
    return fname


def norm_id(cid):
    """'OP15-001_P1' → 'OP15-001_p1' (시세 데이터의 card_image_id 와 같은 꼴)"""
    m = re.fullmatch(r"([A-Z0-9]+-\d+)(?:_([A-Za-z])(\d+))?", cid.strip())
    if not m:
        return cid.strip()
    return m.group(1) + (f"_{m.group(2).lower()}{m.group(3)}" if m.group(2) else "")


def main():
    sets = {}
    out = {"ko": {}, "ja": {}, "en": {}}

    # 한국
    ks = cached("kr_series", kr_series)
    print("한국 팩", len(ks))
    with ThreadPoolExecutor(3) as ex:
        for s, cards in zip(ks, ex.map(lambda s: cached("kr_" + s, lambda: kr_cards(s)), ks)):
            code = code_of(s) or "P"
            sets.setdefault(code, {})["ko"] = short_name(s) if code != "P" else "프로모션"
            for n, nm, img in cards:
                out["ko"][norm_id(n)] = [nm, img.split("downname=")[-1]]
    print("한국 카드", len(out["ko"]))

    # 일본·영문
    for lang, base in (("ja", JP), ("en", EN)):
        opts = cached(lang + "_series", lambda: series_opts(base))
        print(lang, "팩", len(opts))
        with ThreadPoolExecutor(3) as ex:
            for (sid, title), cards in zip(opts, ex.map(lambda o: cached(f"{lang}_{o[0]}", lambda: jp_cards(base, o[0])), opts)):
                cs = codes_of(title)
                if cs:
                    sets.setdefault(cs[0], {})[lang] = short_name(title)
                for cid, nm in cards:
                    out[lang][norm_id(cid)] = nm
        print(lang, "카드", len(out[lang]))

    # 팩 이미지 (언어별 공식 제품 이미지)
    for lang, make in (("ko", kr_products), ("ja", lambda: jp_products(JP)), ("en", lambda: jp_products(EN))):
        prods = cached(lang + "_products", make)
        done = set()
        for code, url in prods:
            if code in done:  # 같은 코드는 첫(최신) 제품 이미지
                continue
            done.add(code)
            f = save_pack(lang, code, url)
            if f:
                sets.setdefault(code, {})[lang + "_pack"] = f
        print(lang, "팩 이미지", len(done))

    path = os.path.join(ROOT, "assets", "op.json")
    by_num = tcg_by_num()
    try:
        out["pids"] = tcg_pids(by_num)
    except Exception as e:  # 시세 그래프용 짝짓기가 실패하면 지난번 짝을 그대로 쓴다
        print("TCGPlayer 짝짓기 실패, 지난번 것을 쓴다", e)
        # 서버(GitHub)에서는 optcgapi 가 401 로 막는다 → 지난번 것, 없으면 기준 데이터(seed/, 앱에 넣은 것)
        for old in (path, os.path.join(ROOT, "seed", "op.json")):
            if not out.get("pids") and os.path.exists(old):
                out["pids"] = json.load(io.open(old, encoding="utf-8")).get("pids", {})
    # 짝이 없는 카드(새 팩 등): 같은 번호의 TCGPlayer 후보와 오늘 시세(센트)를 넣어 두면 앱이 폰에서 optcgapi 시세와 가장 가까운 것을 고른다
    nums = {cid.split("_")[0] for lang in ("ko", "ja", "en") for cid in out[lang] if cid not in out["pids"]}
    out["cands"] = {n: [[pid, round(v * 100)] for pid, v in by_num[n]] for n in sorted(nums) if n in by_num}
    print("짝 없는 카드 번호", len(nums), "후보 넣음", len(out["cands"]))
    json.dump({"sets": sets, **out}, io.open(path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("저장", path, os.path.getsize(path) // 1024, "KB", "팩", len(sets))
    for c in ["OP-15", "OP-01", "EB-04", "ST-01"]:
        print(" ", c, sets.get(c))
    for k in ["OP15-001", "OP15-001_p1", "OP01-120_p2"]:
        print(" ", k, out["ko"].get(k), out["ja"].get(k), out["en"].get(k))


def tcg_by_num():
    """TCGPlayer 원피스(분류 68) 카드 번호 → [(상품번호, 오늘 시장가 USD), ...]. tcgcsv 라서 서버에서도 막히지 않는다."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from build_games import ext, tcg_groups, tcg_products

    def prices(gid):
        u = f"https://tcgcsv.com/tcgplayer/68/{gid}/prices"
        r = json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "card-price-scanner/1.0"}), timeout=60).read())
        best = {}
        for p in r["results"]:
            if isinstance(p.get("marketPrice"), (int, float)):
                best[p["productId"]] = max(p["marketPrice"], best.get(p["productId"], 0))
        return best

    groups = tcg_groups(68)
    with ThreadPoolExecutor(4) as ex:
        prods = list(ex.map(lambda g: tcg_products(68, g["groupId"]), groups))
        prc = list(ex.map(lambda g: prices(g["groupId"]), groups))
    by_num = {}
    for ps, pr in zip(prods, prc):
        for p in ps:
            n = (ext(p).get("Number") or "").strip()
            if n and p["productId"] in pr:
                by_num.setdefault(n, []).append((p["productId"], pr[p["productId"]]))
    return by_num


def tcg_pids(by_num):
    """optcgapi 카드(앱 OpCard.id) → TCGPlayer 상품번호 (카드 시세 그래프: 시세 서버 hist/tcg/68).
    optcgapi 에는 상품번호가 없지만 시세가 TCGPlayer 시장가라서, 같은 카드 번호의 상품 중 오늘 시세가 가장 가까운 것과 짝짓는다
    (패럴렐처럼 번호가 같은 변형도 시세로 갈린다). 서버(GitHub)에서는 optcgapi 가 막혀 예외가 난다."""
    out = {}
    for path in ("/allSetCards/", "/allSTCards/"):
        for c in json.loads(urllib.request.urlopen(urllib.request.Request("https://optcgapi.com/api" + path, headers={"User-Agent": "card-price-scanner/1.0"}), timeout=120).read()):
            v, cands = c.get("market_price"), by_num.get(c["card_set_id"])
            if isinstance(v, (int, float)) and cands:
                out[c.get("card_image_id") or c["card_set_id"]] = min(cands, key=lambda x: abs(x[1] - v))[0]
    print("원피스 TCGPlayer 짝", len(out))
    return out


if __name__ == "__main__":
    main()

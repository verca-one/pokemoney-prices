# 디지몬·리프트바운드 데이터를 공식 사이트(한국어)와 tcgcsv(TCGPlayer 시세 카탈로그)에서 모아
# assets/g_<게임>.json 과 assets/g_packs/*.webp 를 만든다. 카드 이름은 번역하지 않고 공식 표기를 쓴다.
#
#   python tool/build_games.py            # 세 게임 전부
#   python tool/build_games.py digimon    # 하나만
#
# 받은 페이지는 tool/.cache/g 에 저장해 다시 받지 않는다. 사이트마다 동시 2~3건으로만 받는다.
#
# 데이터 형식 (앱 lib/games.dart 가 읽는다)
#   sets:  {"ko": [[코드, 이름, 팩이미지|null], ...최신순], "en": [...]}
#   packs: {"ko": {코드: [카드ID, ...]}, "en": {...}}
#   cards: {카드ID: {"no": 카드 번호, "r": 레어도, "n": {"ko":이름, "en":이름}, "i": {"ko":이미지, "en":이미지}, "g": 시세 그룹}}
#   price: {"type": "tcgcsv", "cat": 63}  → 카드ID = TCGPlayer productId, g = groupId
import hashlib, html, io, json, os, re, sys, time, urllib.parse, urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "tool", ".cache", "g")
PACKS = os.path.join(ROOT, "assets", "g_packs")
os.makedirs(CACHE, exist_ok=True)
os.makedirs(PACKS, exist_ok=True)
H = {"User-Agent": "Mozilla/5.0", "Accept-Language": "ko-KR,ko;q=0.9"}


def fetch(url, tries=6, binary=False):
    for i in range(tries):
        try:
            # tcgcsv 는 프로그램 이름을 밝히라고 한다(일반 브라우저 이름이면 막을 수 있다)
            h = {**H, "User-Agent": "card-price-scanner/1.0"} if "tcgcsv.com" in url else H
            b = urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=90).read()
            return b if binary else b.decode("utf-8", "replace")
        except Exception as e:
            if i == tries - 1 or getattr(e, "code", 0) == 404:
                raise
            # tcgcsv 는 몰아서 받으면 429·401 로 막는다 → 길게 쉬었다 다시
            time.sleep((30 if getattr(e, "code", 0) in (401, 429) else 3) * (i + 1))


def cached(name, make):
    p = os.path.join(CACHE, re.sub(r"[^0-9A-Za-z_.-]", "_", name)[:150] + ".json")
    if os.path.exists(p):
        return json.load(io.open(p, encoding="utf-8"))
    v = make()
    json.dump(v, io.open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return v


def text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def save_pack(game, lang, code, url):
    """팩 이미지를 256px webp 로 줄여 저장. 앱 자산 경로를 돌려준다."""
    if not url:
        return None
    from PIL import Image
    fname = re.sub(r"[^0-9A-Za-z_-]", "_", f"{game}_{lang}_{code}") + ".webp"
    path = os.path.join(PACKS, fname)
    if not os.path.exists(path):
        try:
            im = Image.open(io.BytesIO(fetch(url, binary=True))).convert("RGBA")
            im.thumbnail((256, 256))
            im.save(path, "WEBP", quality=82)
        except Exception as e:
            print("  팩 이미지 실패", game, lang, code, e)
            return None
    return "assets/g_packs/" + fname


# ───────── tcgcsv (TCGPlayer 카탈로그·시세)
def tcg_groups(cat):
    return cached(f"tcg_{cat}_groups", lambda: json.loads(fetch(f"https://tcgcsv.com/tcgplayer/{cat}/groups"))["results"])


def tcg_products(cat, gid):
    return cached(f"tcg_{cat}_{gid}", lambda: json.loads(fetch(f"https://tcgcsv.com/tcgplayer/{cat}/{gid}/products"))["results"])


def ext(p):
    return {e["name"]: e["value"] for e in p.get("extendedData", [])}


def big(url):
    """TCGPlayer 이미지는 200w 가 기본이라 400w 로."""
    return url.replace("_200w.", "_400w.") if url else url


def tcg_all(cat):
    groups = tcg_groups(cat)
    with ThreadPoolExecutor(3) as ex:
        prods = list(ex.map(lambda g: tcg_products(cat, g["groupId"]), groups))
    return list(zip(groups, prods))


def variant(name):
    """'Merukimon (Alternate Art)' → '(Alternate Art)'"""
    m = re.search(r"\(([^)]*)\)\s*$", name)
    return m.group(1) if m else ""


VTAG = {"Alternate Art": "패럴렐", "Rare Pull": "레어 풀", "Signature": "사인", "Overnumbered": "오버넘버", "Textured Foil": "텍스처"}


def ko_tag(v):
    return f" ({VTAG.get(v, v)})" if v else ""


def booster_image(prods):
    for p in prods:
        if not ext(p).get("Number") and re.search(r"booster pack$", p["name"], re.I):
            return big(p.get("imageUrl"))
    for p in prods:
        if not ext(p).get("Number") and "booster" in p["name"].lower():
            return big(p.get("imageUrl"))
    return None


# ───────── 디지몬
def digimon():
    G = "digimon"
    KR = "https://digimoncard.co.kr"
    cards, packs, sets = {}, {"ko": {}, "en": {}}, {"ko": [], "en": []}
    by_no = defaultdict(list)  # 카드 번호 → productId 들

    for g, prods in tcg_all(63):
        code = g["abbreviation"] or str(g["groupId"])
        ids = []
        for p in prods:
            e = ext(p)
            if not e.get("Number"):
                continue
            pid = str(p["productId"])
            no = e["Number"].strip().split()[0]  # 'BT1-001 R' → 'BT1-001' (레어도가 붙어 있는 경우)
            cards[pid] = {"no": no, "r": e.get("Rarity", ""), "n": {"en": p["name"]}, "i": {"en": big(p.get("imageUrl"))},
                          "g": g["groupId"], "v": variant(p["name"])}
            by_no[no].append(pid)
            ids.append(pid)
        if ids:
            packs["en"][code] = ids
            sets["en"].append([code, g["name"], save_pack(G, "en", code, booster_image(prods))])
    print("디지몬 영문 팩", len(sets["en"]), "카드", len(cards))

    # 한국 공식: 카테고리(팩)별 20장씩
    def kr_cats():
        h = fetch(KR + "/index.php?mid=cardlist")
        out = []
        for cid, inner in re.findall(r'href="[^"]*mid=cardlist&(?:amp;)?category=(\d+)"[^>]*>(.*?)</a>', h, re.S):
            t = text(inner)
            if t and cid not in [c for c, _ in out]:
                out.append((cid, t))
        return out

    def kr_cards(cid):
        out, seen = [], set()
        for page in range(1, 40):
            h = fetch(f"{KR}/index.php?mid=cardlist&category={cid}&page={page}")
            items = re.findall(r'<li class="cardno">([^<]+)</li>\s*<li>([^<]*)</li>.*?<div class="card_name">([^<]+)</div>\s*<div class="cardinfo_top">\s*<div class="card_img">\s*<img src="([^"]+)"', h, re.S)
            new = [x for x in items if (x[0], x[3]) not in seen]
            if not new:
                break
            for no, r, nm, img in new:
                seen.add((no, img))
                name = re.sub(r"^\s*" + re.escape(no.strip()) + r"\S*\s*", "", nm).strip()
                out.append([no.strip(), r.strip(), name, KR + img])
        return out

    cats = cached("digimon_kr_cats", kr_cats)
    print("디지몬 한국 팩", len(cats))
    with ThreadPoolExecutor(2) as ex:
        lists = list(ex.map(lambda c: cached(f"digimon_kr_{c[0]}", lambda: kr_cards(c[0])), cats))
    def kr_products():
        out = {}
        for page in range(1, 20):
            h = fetch(f"{KR}/index.php?mid=products&page={page}")
            # 제품 썸네일(class="tmb") 바로 뒤의 제목에서 코드를 읽는다 (로고 이미지와 짝지어지지 않게)
            items = re.findall(r'<img class="tmb" src="\.?(/files/extravar_upload/[^"]+)"[^>]*>.*?<span class="title">[^<]*?(【[A-Z]+-?\d+】)', h, re.S)
            new = [(c, KR + u) for u, c in items if c not in out]
            if not new:
                break
            out.update(new)
        return out

    pack_img = cached("digimon_kr_products", kr_products)
    print("디지몬 한국 팩 이미지", len(pack_img))

    ko_name, ko_img = {}, {}
    for (cid, title), lst in zip(cats, lists):
        ids = []
        for no, r, nm, img in lst:
            ko_name.setdefault(no, html.unescape(nm))  # 공식 사이트 이름에 &amp; 같은 기호가 섞여 온다
            ko_img.setdefault(no, img)  # 같은 번호의 첫 이미지 = 일반판
            ids += by_no.get(no, [])
        if ids:
            code = re.sub(r"\s+", " ", title)
            packs["ko"][code] = list(dict.fromkeys(ids))
            m = re.search(r"【[^】]+】", title)
            sets["ko"].append([code, title, save_pack(G, "ko", cid, pack_img.get(m.group(0)) if m else None)])
    for pid, c in cards.items():
        if c["no"] in ko_name:
            c["n"]["ko"] = ko_name[c["no"]] + ko_tag(c["v"])
            if not c["v"]:
                c["i"]["ko"] = ko_img[c["no"]]
    print("디지몬 한국 카드 이름", sum(1 for c in cards.values() if "ko" in c["n"]), "팩", len(sets["ko"]))
    fill_covers(G, cards, packs, sets)
    return {"name": "디지몬", "editions": ["ko", "en"], "price": {"type": "tcgcsv", "cat": 63},
            "sets": sets, "packs": packs, "cards": cards}


# ───────── 리프트바운드
def riftbound():
    G = "riftbound"

    def gallery(loc):
        h = fetch(f"https://playriftbound.com/{loc}/card-gallery/")
        d = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', h, re.S).group(1))
        items = d["props"]["pageProps"]["page"]["blades"][2]["cards"]["items"]
        return [{"code": x["publicCode"], "name": x["name"], "set": x["set"]["value"]["id"], "setName": x["set"]["value"]["label"],
                 "img": (x.get("cardImage") or {}).get("url")} for x in items]

    off = {loc: cached(f"riftbound_{loc}", lambda: gallery(loc)) for loc in ("ko-kr", "en-us")}
    hangul = re.compile("[가-힣]")
    ko = {x["code"]: x for x in off["ko-kr"]}
    en = {x["code"]: x for x in off["en-us"]}
    ko_sets = {}
    for x in off["ko-kr"]:
        if hangul.search(x["name"]):  # 한국어 이름이 있는 카드 = 한국 발매분
            ko_sets.setdefault(x["set"], x["setName"])
    en_set_name = {x["set"]: x["setName"] for x in off["en-us"]}

    cards, packs, sets = {}, {"ko": {}, "en": {}}, {"ko": [], "en": []}
    for g, prods in tcg_all(89):
        code = (g["abbreviation"] or "").split("/")[0]
        ids = []
        for p in prods:
            e = ext(p)
            num = (e.get("Number") or "").strip()
            if not num:
                continue
            base = re.sub(r"^(\d+)[a-z*]*", r"\1", num)  # 147a/219 → 147/219
            key = f"{code}-{base}"
            pid = str(p["productId"])
            v = variant(p["name"])
            o_en, o_ko = en.get(key), ko.get(key)
            exact = en.get(f"{code}-{num}")  # 변형(061a 등)도 갤러리에 따로 있는 경우
            c = {"no": f"{code}-{num}", "r": e.get("Rarity", ""), "g": g["groupId"], "v": v,
                 "n": {"en": (o_en["name"] + (f" ({v})" if v else "")) if o_en else p["name"]},
                 "i": {"en": (exact or (o_en if num == base else {}) or {}).get("img") or big(p.get("imageUrl"))}}
            # 새 팩 변형(사인 등)은 TCGPlayer 이미지가 아직 없을 때가 있다 → 기본판 공식 이미지를 예비로
            if o_en and o_en.get("img") and o_en["img"] != c["i"]["en"]:
                c["i"]["b"] = o_en["img"]
            if o_ko and hangul.search(o_ko["name"]):
                c["n"]["ko"] = o_ko["name"] + ko_tag(v)
                c["i"]["ko"] = o_ko["img"] if num == base else c["i"]["en"]
            cards[pid] = c
            ids.append(pid)
        if not ids:
            continue
        packs["en"][code] = packs["en"].get(code, []) + ids
        if code not in [s[0] for s in sets["en"]]:
            sets["en"].append([code, en_set_name.get(code, g["name"]), save_pack(G, "en", code, booster_image(prods))])
        if code in ko_sets:
            kids = [i for i in ids if "ko" in cards[i]["n"]]
            if kids:
                packs["ko"][code] = packs["ko"].get(code, []) + kids
                if code not in [s[0] for s in sets["ko"]]:
                    sets["ko"].append([code, ko_sets[code], sets["en"][[s[0] for s in sets["en"]].index(code)][2]])
    fix_riftbound_images(G, cards, packs, sets, off["en-us"])
    print("리프트바운드 영문 팩", len(sets["en"]), "카드", len(cards), "| 한국 팩", len(sets["ko"]),
          "한국 이름", sum(1 for c in cards.values() if "ko" in c["n"]))
    return {"name": "리프트바운드", "editions": ["ko", "en"], "price": {"type": "tcgcsv", "cat": 89},
            "sets": sets, "packs": packs, "cards": cards}


def alive(urls):
    """이미지 주소가 실제로 열리는지 (TCGPlayer 는 사인판·일부 프로모에 이미지가 없어 403). 결과는 캐시."""
    p = os.path.join(CACHE, "alive.json")
    known = json.load(io.open(p, encoding="utf-8")) if os.path.exists(p) else {}

    def head(u):
        try:
            urllib.request.urlopen(urllib.request.Request(u, headers=H, method="HEAD"), timeout=30)
            return True
        except urllib.error.HTTPError as e:
            return e.code not in (403, 404)
        except Exception:
            return True  # 네트워크 문제는 '없음'으로 단정하지 않는다
    todo = [u for u in set(urls) if u not in known]
    with ThreadPoolExecutor(12) as ex:
        known.update(zip(todo, ex.map(head, todo)))
    json.dump(known, io.open(p, "w", encoding="utf-8"))
    return known


def fix_riftbound_images(G, cards, packs, sets, gallery):
    """이미지가 없는 카드는 공식 갤러리 이미지로(같은 번호 기본판 → 프로모는 원래 팩의 같은 번호), 표지 없는 팩은 첫 카드 이미지로."""
    # 프로모(OPP-251/298 등)는 원래 팩의 같은 번호 카드를 다시 찍은 것 → 번호/장수가 같은 공식 카드 이미지
    by_num = {}
    for x in gallery:
        if x.get("img"):
            by_num.setdefault(x["code"].split("-", 1)[-1], x["img"])
    ok = alive([u for c in cards.values() for u in c["i"].values() if u])
    fixed = 0
    for c in cards.values():
        for ed in ("en", "ko"):
            u = c["i"].get(ed)
            if u and not ok.get(u, True):
                num = c["no"].split("-", 1)[-1]
                # 룬 변형(R04b)은 같은 룬 기본 그림(R04)으로
                alt = c["i"].get("b") or by_num.get(num) or by_num.get(re.sub(r"[a-z]$", "", num))
                if alt:
                    c["i"][ed] = alt
                    fixed += 1
                else:
                    del c["i"][ed]
        c["i"].pop("b", None)
    fill_covers(G, cards, packs, sets)
    print("리프트바운드 이미지 바꿈", fixed, "| 표지 없는 팩", [s[0] for s in sets["en"] if not s[2]])


def fill_covers(G, cards, packs, sets):
    """부스터 팩 사진이 없는 팩(스타터덱·프로모·번들)은 그 팩 첫 카드 그림을 표지로."""
    for ed in sets:
        for s in sets[ed]:
            if not s[2]:
                urls = [cards[i]["i"].get(ed) or cards[i]["i"].get("en") for i in packs[ed].get(s[0], [])]
                # 한글 팩 이름은 파일 이름에서 지워져 겹칠 수 있어 해시로
                key = s[0] if s[0].isascii() else "h" + hashlib.md5(s[0].encode()).hexdigest()[:10]
                for u in [u for u in urls if u][:5]:  # 그림이 없는(403) 카드는 건너뛰고 다음 카드
                    s[2] = save_pack(G, ed, key, u)
                    if s[2]:
                        break


DB_JP = "https://www.dbs-cardgame.com/fw/jp/cardlist/"


def dragonball_ja(G, cards, packs, sets):
    """일본 공식 카드 목록(팩별) → 일본 이름·그림. 시세는 번호가 같은 영문판 카드(TCGPlayer)를 쓴다.
    일본판 패러렐(_p1…)은 영문판 변형 카드에, 기본판은 변형 없는 카드에 붙인다. 영문판에 없는 카드는 시세 없이 따로 둔다."""
    def cats():
        h = fetch(DB_JP)
        return re.findall(r'data-val="(58\d{4})"[^>]*>([^<]+)</a>', h)

    def cat_cards(cid):
        h = fetch(f"{DB_JP}?search=true&category%5B0%5D={cid}")
        return re.findall(r'data-src="detail\.php\?card_no=([^"&]+)(?:&(?:amp;)?p=(_p\d+))?"[^>]*>'
                          r'<img[^>]*data-src="\.\./\.\./([^"]+)"[^>]*alt="[^ "]+ ([^"]*)"', h)

    cl = cached("dragonball_jp_cats", cats)
    with ThreadPoolExecutor(2) as ex:
        lists = list(ex.map(lambda c: cached(f"dragonball_jp_{c[0]}", lambda: cat_cards(c[0])), cl))
    by_no = defaultdict(list)
    for pid, c in cards.items():
        by_no[c["no"]].append(pid)
    packs["ja"], sets["ja"] = {}, []
    en_cover = {x[0]: x[2] for x in sets["en"]}
    for (cid, label), lst in zip(cl, lists):
        label = html.unescape(label).strip()
        m = re.search(r"\[([^\]]+)\]\s*$", label)
        code = m.group(1) if m else cid
        ids = []
        for no, par, img, name in lst:
            img = "https://www.dbs-cardgame.com/fw/" + img
            name = html.unescape(name)
            # 하나씩 짝짓기: 기본판 → 변형 없는 첫 카드, _pN → 변형 카드 중 N번째 (보통 패러렐 → 특별판 순, 그다음 등록 순)
            en = sorted(by_no.get(no, []), key=lambda i: (cards[i]["v"] != "Alternate Art", int(i)))
            pool = [i for i in en if bool(cards[i]["v"]) == bool(par)]
            n = int(par[2:]) - 1 if par else 0
            hit = pool[n] if n < len(pool) and "ja" not in cards[pool[n]]["n"] else None
            if hit:
                cards[hit]["n"]["ja"] = name + ((" (パラレル)" if n == 0 else f" (パラレル{n + 1})") if par else "")
                cards[hit]["i"]["ja"] = img
                ids.append(hit)
            else:
                key = f"ja_{no}{par}"
                cards[key] = {"no": no, "r": "", "v": "パラレル" if par else "",
                              "n": {"ja": name + (" (パラレル)" if par else "")}, "i": {"ja": img}}
                ids.append(key)
        if not ids:
            continue
        packs["ja"][code] = packs["ja"].get(code, []) + [i for i in ids if i not in packs["ja"].get(code, [])]
        if code not in [x[0] for x in sets["ja"]]:
            sets["ja"].append([code, re.sub(r"\s*\[[^\]]+\]\s*$", "", label), en_cover.get(code)])


# ───────── 드래곤볼 (Dragon Ball Super Card Game Fusion World)
def dragonball():
    """한국판·공식 카드 목록 수집 없이 tcgcsv 영문 카탈로그만 쓴다 (이름·이미지·번호·등급)."""
    G = "dragonball"
    cards, packs, sets = {}, {"en": {}}, {"en": []}
    for g, prods in tcg_all(80):
        code = (g["abbreviation"] or str(g["groupId"])).split("/")[0]
        ids = []
        for p in prods:
            e = ext(p)
            num = (e.get("Number") or "").strip()
            if not num:
                continue
            pid = str(p["productId"])
            # TCGPlayer 가 같은 이름을 구분하려고 붙인 ' - FB12-044' 는 뺀다
            name = re.sub(r"\s+-\s+" + re.escape(num) + r"\b", "", p["name"])
            cards[pid] = {"no": num, "r": e.get("Rarity", ""), "g": g["groupId"], "v": variant(p["name"]),
                          "n": {"en": name}, "i": {"en": big(p.get("imageUrl"))}}
            ids.append(pid)
        if not ids:
            continue
        packs["en"][code] = packs["en"].get(code, []) + ids
        if code not in [x[0] for x in sets["en"]]:
            sets["en"].append([code, g["name"], save_pack(G, "en", code, booster_image(prods))])
    ok = alive([c["i"]["en"] for c in cards.values() if c["i"].get("en")])
    for c in cards.values():
        if c["i"].get("en") and not ok.get(c["i"]["en"], True):
            del c["i"]["en"]
    dragonball_ja(G, cards, packs, sets)
    fill_covers(G, cards, packs, sets)
    print("드래곤볼 영문 팩", len(sets["en"]), "카드", len(cards), "| 일본 팩", len(sets["ja"]),
          "일본 이름", sum(1 for c in cards.values() if "ja" in c["n"]))
    return {"name": "드래곤볼", "editions": ["ja", "en"], "price": {"type": "tcgcsv", "cat": 80},
            "sets": sets, "packs": packs, "cards": cards}


def main():
    want = sys.argv[1:] or ["digimon", "riftbound", "dragonball"]
    for g in want:
        d = {"digimon": digimon, "riftbound": riftbound, "dragonball": dragonball}[g]()
        path = os.path.join(ROOT, "assets", f"g_{g}.json")
        json.dump(d, io.open(path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        print("저장", path, os.path.getsize(path) // 1024, "KB")


if __name__ == "__main__":
    main()

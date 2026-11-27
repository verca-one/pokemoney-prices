# 한국 공식 카드 사이트(pokemoncard.co.kr)에서 한글 카드 이름·팩 이름·팩 이미지를 모아
# assets/ko.json 을 만든다. 번역하지 않고 공식 표기를 그대로 쓴다.
#
#   python tool/build_ko.py            # 목록 + 이름 전부 (처음엔 20~40분, 이후는 캐시로 빠름)
#   python tool/build_ko.py --lists    # 상품별 카드 목록만 모으고 규모 출력
#
# 사이트에 부담을 주지 않게 동시 4건으로만 받고, 받은 것은 tool/.cache 에 저장해 다시 받지 않는다.
import io, json, os, re, sys, time, urllib.parse, urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "tool", ".cache")
SITE = "https://pokemoncard.co.kr"
H = {"User-Agent": "Mozilla/5.0", "X-Requested-With": "XMLHttpRequest", "Referer": SITE + "/cards"}
os.makedirs(CACHE, exist_ok=True)


def fetch(url, data=None, tries=4):
    for i in range(tries):
        try:
            body = urllib.parse.urlencode(data).encode() if data else None
            req = urllib.request.Request(url, data=body, headers=H)
            return urllib.request.urlopen(req, timeout=40).read().decode("utf-8", "replace")
        except Exception as e:
            if i == tries - 1 or getattr(e, "code", 0) == 404:
                raise
            time.sleep(2 * (i + 1))


def cached(name, make):
    p = os.path.join(CACHE, name + ".json")
    if os.path.exists(p):
        return json.load(io.open(p, encoding="utf-8"))
    v = make()
    json.dump(v, io.open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return v


def goods_names():
    h = fetch(SITE + "/cards")
    m = re.search(r'<select[^>]*name="GoodsName"[^>]*>(.*?)</select>', h, re.S)
    names = [urllib.parse.unquote(v) for v in re.findall(r'<option[^>]*value="([^"]*)"', m.group(1))]
    # '전체' 로 끝나는 것은 시리즈 묶음이라 뺀다
    return [n.replace("&amp;", "&") for n in dict.fromkeys(names) if n and not n.endswith("전체")]


def goods_cards(name):
    """한 상품의 카드 목록: [[CardNum, 이미지경로], ...] (포켓몬·트레이너스·에너지 탭, 30장씩)."""
    out = []
    for tab in (1, 2, 3):
        page = 0
        while True:
            d = {"action": "get_more_cards", "limit": page, "GoodsName": name, "CardTypeNum": tab,
                 "order": "ASC", "orderby": "CardNum"}
            if tab == 1:
                d.update(hp="0,380", retreat="0,5")  # 페이지의 HP·후퇴 범위 기본값
            o = json.loads(fetch(SITE + "/v2/ajax2_dev2", d))
            res = o.get("result") or []
            res = res if isinstance(res, list) else list(res.values())
            out += [[x["CardNum"].strip(), x.get("feature_image") or ""] for x in res]
            if len(res) < 30:
                break
            page += 1
    return out


def product_images():
    """제품정보 페이지의 (상품 이름, 공식 이미지 주소)."""
    out = []
    for cat in ("info1", "info2", "info3"):
        h = fetch(f"{SITE}/card/category/{cat}")
        for src, alt in re.findall(r'<div class="white-panel-img"><img src="([^"]+)" alt="([^"]*)"', h):
            if src.startswith("/"):
                src = SITE + src
            out.append([alt.replace("&amp;", "&").strip(), src.replace("http://", "https://")])
    return out


def card_name(card_num):
    # 공식 데이터에 번호 중간에 공백이 든 항목이 있어 주소를 인코딩한다
    h = fetch(f"{SITE}/cards/detail/{urllib.parse.quote(card_num)}")
    m = re.search(r'<span class="card-hp title">(.*?)</span>', h, re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""


def card_info(card_num):
    """상세 페이지의 [이름, 이미지 경로]. 목록 조회가 빼먹는 카드를 채울 때 쓴다."""
    try:
        h = fetch(f"{SITE}/cards/detail/{urllib.parse.quote(card_num)}")
    except Exception:
        return ["", ""]
    m = re.search(r'<span class="card-hp title">(.*?)</span>', h, re.S)
    name = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""
    im = re.search(r'<img src="[^"]*?(wmimages/[^"]+)"[^>]*class="feature_image"', h)
    return [name, im.group(1) if im else ""]


def parse_img(path):
    """'wmimages/SV/SV4K/SV4K_059.png?w=400' → ('SV/SV4K', 'SV4K', '059', 'png')"""
    m = re.search(r"wmimages/(.+)/([^/_]+)_(\d+)\.(\w+)", path)
    return (m.group(1), m.group(2), m.group(3), m.group(4)) if m else None


def inner(name):
    """'스칼렛&바이올렛 확장팩 「고대의 포효」' → '고대의 포효'"""
    m = re.findall(r"「([^」]+)」", name)
    return m[-1] if m else name


def main():
    names = cached("goods", goods_names)
    print("상품", len(names))

    def one(n):
        key = "g_" + re.sub(r"[^0-9A-Za-z가-힣]+", "_", n)[:80] + "_" + str(abs(hash_stable(n)))
        return n, cached(key, lambda: goods_cards(n))

    with ThreadPoolExecutor(4) as ex:
        lists = dict(ex.map(one, names))

    # 공식 목록 조회는 일부 카드를 빼고 돌려준다(예: 어비스아이 118장 중 3장).
    # 카드 번호(BS+연도+상품+3자리)는 연속이므로, 빈 번호는 상세 페이지를 직접 열어 채운다.
    gap = []
    for g, cards in lists.items():
        groups = defaultdict(set)
        for num_id, _ in cards:
            if re.fullmatch(r"BS\d{10}", num_id):
                groups[num_id[:-3]].add(int(num_id[-3:]))
        for pre, have in groups.items():
            miss = [n for n in range(1, max(have) + 1) if n not in have]
            if len(miss) <= 40:  # 번호 체계가 다른 상품은 건너뛴다
                gap += [(g, f"{pre}{n:03d}") for n in miss]
    extra = {}
    with ThreadPoolExecutor(4) as ex:
        infos = ex.map(lambda t: (t, cached("d_" + t[1], lambda: card_info(t[1]))), gap)
        for (g, cid), (nm, img) in infos:
            if nm and parse_img(img):
                lists[g].append([cid, img])
                extra[cid] = nm
    print("목록에서 빠진 번호", len(gap), "중 상세 페이지로 채운 카드", len(extra))

    # 팩 코드별로 카드와 대표 상품을 정한다 (그 코드 카드가 가장 많은 상품)
    by_set = defaultdict(dict)          # code -> {num: (CardNum, dir, ext)}
    owner = defaultdict(Counter)        # code -> 상품 이름별 장수
    width = {}                          # code -> 이미지 파일의 번호 자릿수 (SM8 은 4자리)
    for g, cards in lists.items():
        for num_id, img in cards:
            p = parse_img(img)
            if not p or "_m." in img:   # _m 은 미러 등 변형 이미지
                continue
            d, code, num, ext = p
            width[code] = len(num)
            by_set[code].setdefault(str(int(num)).zfill(3), (num_id, d, ext))
            owner[code][g] += 1
    total = sum(len(v) for v in by_set.values())
    print("팩 코드", len(by_set), "카드", total)

    # 공식 코드와 시세 데이터 코드는 표기만 다른 경우가 있다 (SM1plus↔SM1+, SM6A↔SM6a)
    ja = {s["id"].lower(): s["id"] for s in json.loads(fetch("https://api.tcgdex.net/v2/ja/sets"))}
    to_ja = lambda c: ja.get(c.lower().replace("plus", "+"))
    keep, owner2, width2, prefix = {}, {}, {}, {}
    for c, v in by_set.items():
        j = to_ja(c)
        if j and j not in keep:
            keep[j], owner2[j], width2[j], prefix[j] = v, owner[c], width[c], c
    owner, width = owner2, width2
    print("시세 데이터(일본판 코드)와 맞는 팩", len(keep), "카드", sum(len(v) for v in keep.values()))
    print("안 맞는 코드 예:", sorted(c for c in by_set if not to_ja(c))[:40])
    if "--lists" in sys.argv:
        return

    imgs = cached("product_images", product_images)
    todo = [(c, n, v[0]) for c, cards in keep.items() for n, v in cards.items()]

    def name_of(t):
        code, num, card_num = t
        if card_num in extra:
            return code, num, extra[card_num]
        try:
            return code, num, cached("c_" + re.sub(r"\W", "_", card_num), lambda: card_name(card_num))
        except Exception as e:  # 한 장이 실패해도 나머지는 계속 (다음 실행 때 다시 시도)
            print("이름 실패", card_num, e, flush=True)
            return code, num, ""

    done = 0
    cards = {}
    with ThreadPoolExecutor(4) as ex:
        for code, num, nm in ex.map(name_of, todo):
            done += 1
            if nm:
                cards[f"{code}-{num}"] = nm
            if done % 500 == 0:
                print(f"이름 {done}/{len(todo)}", flush=True)

    # 팩 이미지: 공식 제품 이미지를 256px 로 줄여 assets/packs 에 넣는다 (원본은 1MB 안팎이라 그대로 못 쓴다)
    from PIL import Image
    pack_dir = os.path.join(ROOT, "assets", "packs")
    os.makedirs(pack_dir, exist_ok=True)
    accessory = re.compile("실드|케이스|플레이매트|스토리지|바인더|파일|코인|다이스")

    def pack_image(g, short):
        if any(t == g for t, _ in imgs):
            return next(u for t, u in imgs if t == g)
        cand = [(t, u) for t, u in imgs if f"「{short}」" in t and not accessory.search(t)]
        cand.sort(key=lambda x: "팩" not in x[0])  # 팩 상품을 먼저
        return cand[0][1] if cand else None

    sets = {}
    for code, cs in keep.items():
        g = owner[code].most_common(1)[0][0]
        short = inner(g)
        fname = code.replace("+", "plus") + ".webp"
        path = os.path.join(pack_dir, fname)
        url = pack_image(g, short)
        if not os.path.exists(path):
            if url:
                try:
                    req = urllib.request.Request(url, headers=H)
                    im = Image.open(io.BytesIO(urllib.request.urlopen(req, timeout=40).read())).convert("RGBA")
                    im.thumbnail((256, 256))
                    im.save(path, "WEBP", quality=82)
                except Exception as e:
                    print("팩 이미지 실패", code, e)
        any_card = next(iter(cs.values()))
        # 사이트가 카드 이미지를 webp 로만 준다 (목록의 png·jpg 주소는 403). 파일 이름 앞부분은 폴더명과 대소문자가 다를 수 있다 (SM8B/SM8b_001)
        sets[code] = {"name": short, "full": g, "dir": any_card[1], "f": prefix[code], "ext": "webp"}
        if width[code] != 3:
            sets[code]["w"] = width[code]
        if os.path.exists(path):
            sets[code]["pack"] = fname
        if url:  # 제품정보 페이지 순서(최신이 0) — 앱에서 최신순 정렬에 쓴다
            sets[code]["o"] = next(i for i, (_, u) in enumerate(imgs) if u == url)

    out = os.path.join(ROOT, "assets", "ko.json")
    json.dump({"sets": sets, "cards": cards}, io.open(out, "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
    print("저장", out, "팩", len(sets), "(팩 이미지 있는 팩", sum(1 for s in sets.values() if "pack" in s), ")",
          "카드 이름", len(cards), "/", len(todo), "크기", os.path.getsize(out) // 1024, "KB")
    print("팩 이미지 없는 팩:", [f"{c}:{v['name']}" for c, v in sets.items() if "pack" not in v])


def hash_stable(s):
    h = 0
    for ch in s:
        h = (h * 131 + ord(ch)) % 1000000007
    return h


if __name__ == "__main__":
    main()

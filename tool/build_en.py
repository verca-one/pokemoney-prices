# 포켓몬 영문판: TCGdex 에 없는 카드 이미지와 팩(부스터) 이미지를 TCGPlayer 카탈로그(tcgcsv)에서 채워
# assets/en.json 과 assets/packs/en_<세트>.webp 를 만든다.
#
#   python tool/build_en.py
#
# en.json: {"cards": {TCGdex 카드ID: 이미지 주소}, "packs": {TCGdex 세트ID: 팩 이미지 파일}, "pids": {TCGdex 카드ID: TCGPlayer 상품번호}}
# pids 는 서버 인기카드 계산(tool/build_popular.py)에 쓴다.
# 세트 짝: TCGdex 세트 약칭(abbreviation.official) = tcgcsv 그룹 약칭. 카드 짝: (번호, 공식 장수).
import io, json, os, re, sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_games import ROOT, alive, big, booster_image, cached, ext, fetch, tcg_groups, tcg_products  # noqa: E402

PACKS = os.path.join(ROOT, "assets", "packs")


def save_pack(sid, url):
    from PIL import Image
    fname = re.sub(r"[^0-9A-Za-z_-]", "_", f"en_{sid}") + ".webp"
    path = os.path.join(PACKS, fname)
    if not os.path.exists(path):
        try:
            im = Image.open(io.BytesIO(fetch(url, binary=True))).convert("RGBA")
            im.thumbnail((256, 256))
            im.save(path, "WEBP", quality=82)
        except Exception as e:
            print("팩 이미지 실패", sid, e)
            return None
    return fname


def num_key(num, total=None):
    """'001/030' → (1, 30), 'TG01' → 'TG01'"""
    m = re.fullmatch(r"0*(\d+)(?:/0*(\d+))?", num.strip())
    if not m:
        return num.strip().split("/")[0].upper()
    return (int(m.group(1)), int(m.group(2)) if m.group(2) else total)


def cover_from_cards(d, cards, packs):
    """부스터 사진도 로고도 없는 팩(프로모·에너지·기념 세트)은 첫 카드 그림을 표지로."""
    if d["id"] in packs or d.get("logo"):
        return
    for c in d.get("cards", [])[:8]:
        u = (c.get("image") and c["image"] + "/high.webp") or cards.get(c["id"])
        if u and (img := save_pack(d["id"], u)):
            packs[d["id"]] = img
            return


def main():
    pocket = {x["id"] for x in json.loads(fetch("https://api.tcgdex.net/v2/en/series/tcgp"))["sets"]}  # 디지털 카드
    sets = [x for x in json.loads(fetch("https://api.tcgdex.net/v2/en/sets")) if x["id"] not in pocket]
    with ThreadPoolExecutor(4) as ex:
        details = list(ex.map(lambda s: cached(f"tcgdex_en_{s['id']}", lambda: json.loads(fetch(f"https://api.tcgdex.net/v2/en/sets/{s['id']}"))), sets))
    groups = tcg_groups(3)
    by_abbr = {}
    for g in groups:
        by_abbr.setdefault((g.get("abbreviation") or "").upper(), []).append(g)

    # 최근 팩은 TCGdex 에 그림 주소만 있고 실제 그림이 없는(404) 카드가 있다 → 없는 것으로 보고 채운다
    recent = [c for d in details[-40:] for c in d.get("cards", []) if c.get("image")]
    ok = alive([c["image"] + "/low.webp" for c in recent])
    for c in recent:
        if not ok.get(c["image"] + "/low.webp", True):
            c["image"] = None
    cards, packs, pids = {}, {}, {}
    for d in details:
        abbr = ((d.get("abbreviation") or {}).get("official") or "").upper()
        cand = by_abbr.get(abbr, []) if abbr else []
        if len(cand) > 1:  # 약칭이 겹치면 이름이 같은 그룹을 앞에
            cand.sort(key=lambda g: not g["name"].lower().endswith(d["name"].lower()))
        if not cand:
            cand = [g for g in groups if g["name"].lower().endswith(": " + d["name"].lower())]
        prods = [p for g in cand for p in tcg_products(3, g["groupId"])]
        b = booster_image(tcg_products(3, cand[0]["groupId"])) if cand else None
        img = save_pack(d["id"], b) if b else None
        if img:
            packs[d["id"]] = img
        if not cand:
            cover_from_cards(d, cards, packs)
            continue
        total = (d.get("cardCount") or {}).get("official")
        by_num, pid_num = {}, {}
        for p in prods:
            n = ext(p).get("Number")
            if n:
                pid_num.setdefault(num_key(n, total), p["productId"])
            if n and p.get("imageUrl"):
                by_num.setdefault(num_key(n, total), big(p["imageUrl"]))
        for c in d.get("cards", []):
            if pid := pid_num.get(num_key(c["localId"], total)):
                pids[c["id"]] = pid
            if not c.get("image"):
                u = by_num.get(num_key(c["localId"], total))
                if u:
                    cards[c["id"]] = u
        cover_from_cards(d, cards, packs)
    out = os.path.join(ROOT, "assets", "en.json")
    json.dump({"cards": cards, "packs": packs, "pids": pids}, io.open(out, "w", encoding="utf-8"), separators=(",", ":"))
    no_img = sum(1 for d in details for c in d.get("cards", []) if not c.get("image"))
    print("영문 세트", len(details), "팩 이미지", len(packs), "| 이미지 없는 카드", no_img, "중 채움", len(cards))


if __name__ == "__main__":
    main()

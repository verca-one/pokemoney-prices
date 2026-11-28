# 포켓몬 일본판: TCGdex 일본판에는 카드 그림이 없어서, TCGPlayer 일본판 카탈로그(tcgcsv 분류 85)에서
# 카드 그림과 팩(부스터) 사진을 채워 assets/ja.json 과 assets/packs/ja_<세트>.webp 를 만든다.
#
#   python tool/build_ja.py
#
# ja.json: {"cards": {TCGdex 카드ID: 그림 주소}, "pids": {TCGdex 카드ID: TCGPlayer 상품번호}, "packs": {TCGdex 세트ID: 팩 그림 파일}}
# 상품번호는 카드 시세 그래프(시세 서버 hist/tcg/85)에 쓴다.
# 세트 짝: TCGdex 일본판 세트ID = tcgcsv 그룹 약칭 (SV2a, M2 …, 대소문자 무시). 카드 짝: (번호, 공식 장수).
# 부스터 사진이 없는 팩(덱·프로모)은 첫 카드 그림을 표지로 쓴다.
import io, json, os, re, sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_games import ROOT, big, booster_image, cached, ext, fetch, tcg_groups, tcg_products  # noqa: E402
from build_en import num_key  # noqa: E402

PACKS = os.path.join(ROOT, "assets", "packs")


def save_pack(sid, url):
    from PIL import Image
    fname = re.sub(r"[^0-9A-Za-z_-]", "_", f"ja_{sid}") + ".webp"
    path = os.path.join(PACKS, fname)
    if not os.path.exists(path):
        try:
            im = Image.open(io.BytesIO(fetch(url, binary=True))).convert("RGBA")
            im.thumbnail((256, 256))
            im.save(path, "WEBP", quality=82)
        except Exception as e:
            print("팩 그림 실패", sid, e)
            return None
    return fname


def main():
    sets = json.loads(fetch("https://api.tcgdex.net/v2/ja/sets"))
    with ThreadPoolExecutor(4) as ex:
        details = list(ex.map(lambda s: cached(
            f"tcgdex_ja_{s['id']}", lambda: json.loads(fetch(f"https://api.tcgdex.net/v2/ja/sets/{s['id']}"))), sets))
    by_abbr = {}
    for g in tcg_groups(85):
        by_abbr.setdefault((g.get("abbreviation") or "").upper(), []).append(g)

    cards, pids, packs, matched = {}, {}, {}, 0
    for d in details:
        cand = by_abbr.get(d["id"].upper(), [])
        if not cand:
            continue
        matched += 1
        prods = [p for g in cand for p in tcg_products(85, g["groupId"])]
        total = (d.get("cardCount") or {}).get("official")
        by_num = {}
        for p in prods:
            n = ext(p).get("Number")
            if n:
                n = re.sub(r"/[A-Za-z].*$", "", n)  # 프로모 '288/SV-P' → '288' (TCGdex 는 번호만)
                by_num.setdefault(num_key(n, total), p)
        for c in d.get("cards", []):
            p = by_num.get(num_key(c["localId"], total))
            if p:
                pids[c["id"]] = p["productId"]
                if p.get("imageUrl"):
                    cards[c["id"]] = big(p["imageUrl"])
        b = booster_image(prods)
        img = save_pack(d["id"], b) if b else None
        for c in ([] if img else d.get("cards", [])[:8]):  # 부스터 사진이 없으면 첫 카드 그림
            if cards.get(c["id"]) and (img := save_pack(d["id"], cards[c["id"]])):
                break
        if img:
            packs[d["id"]] = img
    out = os.path.join(ROOT, "assets", "ja.json")
    json.dump({"cards": cards, "pids": pids, "packs": packs}, io.open(out, "w", encoding="utf-8"), separators=(",", ":"))
    total_cards = sum(len(d.get("cards", [])) for d in details)
    print("일본판 세트", len(details), "짝", matched, "팩 그림", len(packs), "| 카드", total_cards, "중 그림", len(cards))


if __name__ == "__main__":
    main()

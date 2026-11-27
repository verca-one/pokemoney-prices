# 포켓몬 일본판 카드 이름 → 공식 한글 이름 사전 (assets/ja_ko.json).
#
#   python tool/build_ja_ko.py
#
# 한·일 판에서 같은 팩 코드·번호인 카드끼리 이름을 짝짓되, 번호 순서가 어긋나는 팩·트레이너스가 많아서
# 카드 이름 속 포켓몬 이름이 공식 한·일 포켓몬 이름표(PokeAPI pokemon_species_names)로 서로 맞는 짝만 믿는다.
# 같은 일본어 이름에 맞는 짝이 여럿이면 가장 많이 나온 한글 이름을 고른다. 번역은 하지 않는다 (공식 표기만).
# 출력: {"일본어 카드 이름": "한글 카드 이름"}. 앱 lib/ko.dart Ko.jaKo.
import csv, io, json, os, sys, urllib.parse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_games import ROOT, cached, fetch  # noqa: E402

SPECIES = "https://raw.githubusercontent.com/PokeAPI/pokeapi/master/data/v2/csv/pokemon_species_names.csv"


def species():
    """일본어 포켓몬 이름 → 한글 이름 (긴 이름부터 찾게 길이순)."""
    rows = list(csv.DictReader(io.StringIO(fetch(SPECIES))))
    ja = {r["pokemon_species_id"]: r["name"] for r in rows if r["local_language_id"] == "1"}
    ko = {r["pokemon_species_id"]: r["name"] for r in rows if r["local_language_id"] == "3"}
    pairs = {ja[i]: ko[i] for i in ja if i in ko}
    return sorted(pairs.items(), key=lambda p: -len(p[0]))


def agrees(ja_name, ko_name, sp):
    """카드 이름에 든 포켓몬이 양쪽에서 같은가. 포켓몬이 없는 이름(트레이너스·에너지)은 믿지 않는다."""
    for j, k in sp:
        if j in ja_name:
            return k in ko_name
    return False


def main():
    sp = species()
    ko = json.load(io.open(os.path.join(ROOT, "assets", "ko.json"), encoding="utf-8"))["cards"]
    sets = json.loads(fetch("https://api.tcgdex.net/v2/ja/sets"))
    with ThreadPoolExecutor(4) as ex:
        details = list(ex.map(lambda s: cached(
            f"tcgdex_ja_{s['id']}",
            lambda: json.loads(fetch(f"https://api.tcgdex.net/v2/ja/sets/{urllib.parse.quote(s['id'])}"))), sets))
    seen = defaultdict(Counter)
    for d in details:
        for c in (d or {}).get("cards", []):
            k = ko.get(c["id"])
            if k and c.get("name") and agrees(c["name"], k, sp):
                seen[c["name"]][k] += 1
    out = {ja: c.most_common(1)[0][0] for ja, c in seen.items()}
    json.dump(out, io.open(os.path.join(ROOT, "assets", "ja_ko.json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
    print("포켓몬 이름표", len(sp), "카드 이름", len(out))


if __name__ == "__main__":
    main()

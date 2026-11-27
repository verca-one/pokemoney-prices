# 포켓원피스 시세 서버

매일 한국 시간 오전 6시에 포켓몬 일본판·영문판 최신 팩 60개씩의 카드 시세를 모아
GitHub Pages 에 파일로 올립니다. 앱은 카드마다 묻는 대신 팩 파일 하나를 받아 빠릅니다.

## 처음 한 번 설정

1. GitHub 에서 **공개(Public)** 저장소를 새로 만듭니다 (예: `pokemoney-prices`).
2. 이 `server` 폴더 안의 파일을 그 저장소 맨 위에 올립니다.
   - `build_prices.py`
   - `.github/workflows/prices.yml`
3. 저장소 **Settings → Pages → Build and deployment → Source** 를 **GitHub Actions** 로 바꿉니다.
4. **Actions 탭 → prices → Run workflow** 로 한 번 돌립니다 (10분 안팎).
5. 끝나면 주소가 나옵니다: `https://<아이디>.github.io/<저장소>`
   `https://<아이디>.github.io/<저장소>/pokemon/en/index.json` 이 열리면 성공입니다.
6. 앱 `lib/tcgdex.dart` 의 `priceServer` 에 그 주소를 넣고 앱을 다시 빌드합니다.

## 참고

- 수집 규칙을 바꾸면 앱 `tool/build_prices.py` 를 고치고 이 저장소의 `build_prices.py` 에도 복사합니다.
- 저장소가 60일 동안 아무 변화가 없으면 GitHub 가 예약 실행을 멈춥니다. 메일이 오면 Actions 탭에서 다시 켜면 됩니다.
- 서버가 멈추거나 없는 팩은 앱이 예전처럼 TCGdex 에 직접 묻습니다.

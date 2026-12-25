# Instagram 공식 연동 가이드 (Meta Business Discovery API — 무료 · 약관 100% 준수)

RESCENE Fan Hub는 인스타그램 아이디/비밀번호 저장이나 비공식 스크래핑을 일절 사용하지 않고,
Meta가 공식 제공하는 **Instagram Graph API (`business_discovery`)** 를 통해 `@rescene_official` · `@remini.friends`의 최신 포스트·릴스·캡션·원문 링크를 매시간 합법적으로 수집합니다.

---

## 1단계. 본인 인스타그램 프로페셔널(크리에이터) 전환 (1분 · 무료)
1. 인스타그램 앱 → **설정 및 활동 → 계정 유형 및 도구 → 프로페셔널 계정으로 전환** 선택 (**크리에이터** 추천, 무료).
2. Facebook 앱/웹에서 본인용 **빈 Facebook 페이지** 1개 생성(비공개/최소 정보 가능) 후 **Facebook 페이지 설정 → 연결된 계정 → Instagram**에서 본인 인스타 계정을 연결합니다.

## 2단계. Meta 개발자 앱 생성 (2분 · 무료)
1. [Meta for Developers](https://developers.facebook.com/) 접속 후 로그인 → **내 앱 → 앱 만들기**.
2. 유형: **기타(Other) → 비즈니스(Business)** 선택 후 앱 이름 입력(예: `RESCENE Personal Hub`).
3. 앱 대시보드에서 **Instagram** 및 **Facebook 로그인(비즈니스용)** 제품을 추가합니다.
   - 본인 개인 전용 **개발 모드(Development Mode)** 에서는 별도 사업자 인증이나 앱 심사 없이 바로 토큰 발급 및 테스트가 가능합니다.

## 3단계. `IG_ACCESS_TOKEN` 및 `IG_USER_ID` 발급 (2분)
1. Meta for Developers 상단 **도구 → Graph API 탐색기(Graph API Explorer)** 이동.
2. 우측에서 방금 만든 앱 선택 → 권한 추가:
   - `instagram_basic`
   - `instagram_manage_insights`
   - `pages_show_list`
   - `pages_read_engagement`
3. **Access Token 생성** 클릭 후 본인 Facebook 페이지 & 연결된 Instagram 계정을 체크해 승인.
4. 생성된 토큰 옆 **파란색 `i` 아이콘 → 액세스 토큰 도구에서 열기 → 하단 [액세스 토큰 연장]** 클릭 → **60일짜리 장기 토큰(`IG_ACCESS_TOKEN`)** 복사!
5. Graph API 탐색기 입력창에 아래를 입력하고 **제출**을 눌러 본인 Instagram 비즈니스/크리에이터 숫자 ID(`1784...` 형태)를 확인합니다:
   ```
   me/accounts?fields=instagram_business_account{id,username}
   ```
   결과에 나오는 `instagram_business_account.id` 값이 **`IG_USER_ID`** 입니다.

## 4단계. GitHub Actions Secrets에 등록
[`lyujaemin/rescene-fan-hub-data` → Settings → Secrets and variables → Actions](https://github.com/lyujaemin/rescene-fan-hub-data/settings/secrets/actions)에서 아래 시크릿을 추가하세요.

| Secret 이름 | 필수 여부 | 설명 |
| :--- | :---: | :--- |
| `IG_ACCESS_TOKEN` | **필수** | 3단계에서 연장한 60일 장기 토큰 |
| `IG_USER_ID` | **필수** | `1784...` 형태의 본인 인스타 프로페셔널 숫자 ID |
| `META_APP_ID` | 선택 (자동 갱신용) | Meta 앱 대시보드 → 앱 설정 → 기본 설정의 앱 ID |
| `META_APP_SECRET` | 선택 (자동 갱신용) | 앱 설정 → 기본 설정의 앱 시크릿 코드 |
| `GH_SECRET_PAT` | 선택 (자동 갱신용) | GitHub Fine-grained PAT (`rescene-fan-hub-data` 저장소 `Secrets: Read & write` 권한) |

- `IG_ACCESS_TOKEN` + `IG_USER_ID` 두 개만 등록해도 **다음 정각(또는 Actions → `Sync RESCENE Static JSON Feed` → `Run workflow` 수동 실행)** 부터 `@rescene_official` · `@remini.friends` 최신 인스타 포스트·릴스가 Android · iOS 앱에 자동 반영됩니다!
- `META_APP_ID`, `META_APP_SECRET`, `GH_SECRET_PAT`까지 등록하면 매월 1일·15일마다 `Refresh Meta Instagram Long-Lived Token` 워크플로가 만료 전에 토큰을 자동으로 갱신해 영구 무인 운영이 가능합니다.

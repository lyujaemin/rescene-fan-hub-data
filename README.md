# RESCENE Fan Hub — Public Static JSON Feed

Android & iPhone용 **RESCENE Fan Hub** 앱이 서버 비용 없이 1시간마다 최신 공식 스케줄·팝업·뉴스를 동기화하는 공개 정적 JSON 피드 저장소입니다.

## 공개 엔드포인트 (앱 자동 연결)
- **통합 번들**: `https://raw.githubusercontent.com/lyujaemin/rescene-fan-hub-data/main/data/bundle.json`
- **CDN 미러**: `https://cdn.jsdelivr.net/gh/lyujaemin/rescene-fan-hub-data@main/data/bundle.json`
- **피드 단독**: `https://raw.githubusercontent.com/lyujaemin/rescene-fan-hub-data/main/data/feed.json`
- **일정 단독**: `https://raw.githubusercontent.com/lyujaemin/rescene-fan-hub-data/main/data/schedules.json`

## 수집 소스
1. **공식 YouTube RSS** (`@RESCENE_official`, `@helloiamwoninicetomeetyou`)
2. **실시간 K-POP 스케줄** (Blip SSR 스케줄 + 공식 캘린더 원문 링크)
3. **Google News 한국어 RSS** (팝업스토어·브랜드 협업·콘서트·시상식·속보)
4. **선택적 Gemini Helium AI 추출**: 저장소 `Settings → Secrets → Actions`에 `GEMINI_API_KEY`를 추가하면 기사 헤드라인에서 신규 팝업·일정을 Gemini Helium이 자동 추출합니다.
5. **수동 검증 이벤트**: `data/curated_events.json`을 수정하면 즉시 워크플로우가 재실행되어 모든 앱에 반영됩니다.

---
name: kis-api
description: "한국투자증권 KIS Developers API 연동 지침. API 포털 및 공식 샘플 참조 규칙, TR ID 추적 기록 의무, 호출 제한 및 모의/실전 환경 분리 정책을 안내합니다."
---

# Skill: KIS API Integration

이 스킬은 한국투자증권 Open API를 활용하여 국내주식 시세 및 주문 어댑터를 구현할 때의 표준 프로세스를 정의합니다.

## 1. 공식 참조 규칙 (Reference Guideline)
- **공식 소스:** 한국투자증권 공식 깃허브 `https://github.com/koreainvestment/open-trading-api`의 2026-06-11 기준 `main` 브랜치 커밋 `33e0e1e65cd1c8c8b639531483ec0b327087bab1`을 정본 참조로 사용합니다.
- **기록 의무:** KIS 관련 연동 모듈 추가/수정 시, 주석이나 구현 명세서에 아래 예시와 같이 **기능별 API 추적성 기록**을 반드시 기재해야 합니다.
  ```text
  기능명: 국내주식 현물 주문
  공식 API 포털 확인일: 2026-06-11
  공식 저장소 커밋: 33e0e1e65cd1c8c8b639531483ec0b327087bab1
  참조 파일 경로: examples_llm/domestic_stock/chk_order.py
  REST 엔드포인트: /uapi/domestic-stock/v1/trading/order-cash
  TR ID: TTTC0802U (실전) / VTTC0802U (모의)
  호출 제한 정책: 초당 2회 한도, 지수 백오프 적용
  ```

## 2. 모의(Virtual)와 실전(Real) 환경 분리
- **Fail-Closed 환경 매칭:** `.env` 내 `TRADING_MODE`와 `KIS_ENV`가 일치하지 않는 경우 프로세스 시동을 거부합니다.
- **모의(kis_virtual) 주문 승인:** 모의투자 환경(`kis_virtual`)에서 주문 어댑터와 OMS, Reconciler의 정합성이 완벽히 작동하는 것을 검증하기 전에는 실전용 주문 TR(예: `TTTC0802U`) 코드를 매핑하거나 활성화해서는 안 됩니다.

## 3. 호출 한도 및 오류 대응 (Rate Limits & Fail-closed)
- KIS REST API의 초당 호출 속도 제한(Rate Limit, 예: 모의 초당 2회, 실전 초당 20회) 초과 시 HTTP 429 혹은 KIS 자체 한도 초과 오류 코드를 수신합니다.
- API 호출 제한 응답 수신 시, 최대 3회 이내의 지수 백오프(Exponential Backoff) 기반 재시도를 적용하며, 연속 실패 시 즉시 신규 주문 생성을 차단(`fail-closed`)하고 오류를 상위 모듈로 전파합니다.
- 토큰 발급/갱신 실패 시에도 신규 주문을 자동으로 전면 중단해야 합니다.
- WebSocket 체결 이벤트는 실시간 대시보드 및 리스너 모니터링에만 사용하고, 최종적인 체결 확정 및 포지션 동기화는 REST API 조회를 통한 주기적 Reconciliation으로 수행합니다.

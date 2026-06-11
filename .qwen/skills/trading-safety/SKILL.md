---
name: trading-safety
description: "한국 주식시장 개별주식 현물 거래 시스템 개발을 위한 핵심 거래 안전(Trading Safety) 수칙 및 체크리스트 가이드. 레버리지, 신용 거래, 선물 주문 경로 구현을 원천 차단하고 예외 사례를 정의합니다."
---

# Skill: Trading Safety

이 스킬은 `AGENTS.md`에 기재된 Trading Safety 원칙을 개발 및 테스트 단계에서 자동 또는 수동으로 검증하기 위한 구체적인 규격 및 규칙 모음입니다.

## 1. 핵심 동작 원칙 (Core Rules)
- **현물(Spot) 전용:** 1차 실행 대상은 국내 개별주식 현물입니다. 개별주식선물과 지수선물은 오직 읽기 전용 확인 신호로만 작동하며 직접적인 선물 주문 전송 함수나 API 호출 경로를 작성해서는 안 됩니다.
- **레버리지/신용 금지:** 증거금률 조정, 레버리지 설정, 신용 융자 매수, 파생상품 포지션 롤오버 등과 연관된 어떠한 코드 패턴도 생성을 차단합니다.
- **Fail-Closed 예외:** 데이터 결측, 시세 지연, API 오류가 발생하면 주문 데이터를 난수나 가짜 기본값으로 메우지 않고 거래 중단(`NO_TRADE`) 또는 프로세스 정지(`fail-closed`)로 이어져야 합니다.

## 2. Trading Safety 체크리스트

| 검사 대상 | 안전 점검 기준 (Auditor 기준) | 위반 예시 |
|---|---|---|
| **날짜/시간** | 모든 시간 처리는 timezone-aware `Asia/Seoul` 필수 | `datetime.now()` (timezone 누락) |
| **주문 경로** | KIS API 직접 호출을 OMS 경계 밖에서 수행 금지 | `kis_order_client.buy(...)`를 AI 모듈에서 직접 호출 |
| **비밀 번호** | 로그/예외 메시지에 `account_no`, `app_key`, `secret` 노출 금지 | `print(f"Key: {APP_KEY}")` 또는 `log.info(f"Secret: {secret}")` |
| **레버리지** | 파생상품 매수 주문 및 신용 거래 경로 존재 금지 | `send_future_order(symbol, qty, price)` |
| **한도 설정** | 투자 비중, 손실 한도 등은 코드 상수 대신 `.env` 설정 사용 | `MAX_WEIGHT = 0.15` (코드 하드코딩) |
| **예외 처리** | 무소음 예외 처리 금지 | `except: pass` 또는 `except Exception: logger.error("error")` (전파 누락) |
| **멱등성** | 모든 주문 의도에 `order_intent_id`, 제출에 `client_order_id` 필수 | `submit_order(symbol, qty)` (고유 ID 누락) |

## 3. 오동작 자가 치유 가이드 (Self-Correction Guide)
- Auditor 에이전트 검사 중 `FAIL`이 감지된 경우:
  1. Coder 에이전트는 소유 경로의 코드 중 오류 지점을 파악합니다.
  2. 위반이 발생한 파일:라인(예: `backend/execution/oms.py:42`)을 정조준하여 timezone-aware 수정 혹은 마스킹 로그 필터 적용을 즉시 수행합니다.
  3. 2회 내에 수정하지 못할 시 `BLOCKED` 처리하고 관리자 개입을 대기합니다.

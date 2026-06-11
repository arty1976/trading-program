---
name: testing
description: "pytest 기반의 실패 경로 우선(Fail-first) 테스트 작성 가이드. 주문 상태 머신 비정상 전이, 데이터 결측 대응, 중복 주문 멱등성 검증, TTL 만료 시나리오를 정의합니다."
---

# Skill: Testing Standards

본 문서는 테스터 에이전트가 `backend/tests/` 내에 구현할 pytest 코드의 구조적 표준과 필수 검증 시나리오를 다룹니다.

## 1. 핵심 동작 원칙 (Core Rules)
- **독립 격리성:** 각 테스트 케이스는 DB 커넥션 및 외부 네트워크를 Mock 객체 또는 파일 기반 mock_client 등으로 격리(Isolation) 처리해야 하며, 실제 브로커 서버로 통신하지 않습니다.
- **Fail-first 패턴:** 정상 작동보다 예외 조건(오류 응답, 제한 위반)이 올바르게 차단 및 예외 전파되는지를 먼저 검증합니다.

## 2. 필수 테스트 시나리오 및 예제

### A. 주문 상태 머신 비합리적 전이 차단
- `SUBMITTED` 상태가 아닌 `CREATED` 상태에서 갑자기 `FILLED`로의 직접 전이 시도 시 `InvalidStateTransition` 예외가 발생하는지 확인합니다.

### B. 데이터 결측에 따른 Data Quality Guard 작동
- 팩터 계산 시 특정 종목의 종가가 누락(`None` 또는 0 이하)되었을 경우, 임의 값 보정 대신 `NO_TRADE` 혹은 `DataQualityError`가 올바르게 발생하는지 검증합니다.

### C. 멱등성 및 중복 주문 검증
- 동일한 `order_intent_id` 및 `client_order_id`를 가진 주문 요청이 연속해서 2번 발생할 경우, 두 번째 요청은 중복 주문으로 거부(Rejected)되고 1개의 실제 주문 정보만 관리되는지 대조합니다.

### D. Signal TTL 만료 시나리오
- AI 판단의 `valid_until`에 설정된 시각이 현재 시각보다 과거일 때, OMS 주문 생성부가 해당 신호를 폐기(`SignalExpiredException`)하는지 확인합니다.

## 3. Pytest 모범 코드 규격
```python
import pytest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import Mock

def test_signal_ttl_expiry():
    # 1. 10분 전 만료된 시각 설정
    seoul_tz = ZoneInfo("Asia/Seoul")
    expired_time = datetime.now(seoul_tz) - timedelta(minutes=10)
    
    # 2. 만료된 신호 객체 정의
    signal = {
        "symbol": "005930",
        "decision": "BUY",
        "valid_until": expired_time.isoformat()
    }
    
    # 3. 검증기 또는 OMS 호출 시 만료 에러 발생 검증
    from backend.ai.decision_validator import AIDecisionValidator
    validator = AIDecisionValidator()
    
    with pytest.raises(ValueError, match="Signal has expired"):
        validator.validate(signal)
```

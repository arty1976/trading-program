---
name: db-schema
description: "한국 퀀트 자동매매 프로그램의 14개 필수 테이블 구조 및 무결성 제약조건 가이드. 중복 주문 방지 유니크 인덱스, AI 판단 원문 JSON 보존 규칙을 규정합니다."
---

# Skill: DB Schema Guidelines

이 스킬은 데이터베이스 스펙(DDL 및 SQLAlchemy 모델) 정의 시 충족해야 하는 제약조건 및 테이블 구조 표준을 제시합니다.

## 1. 14개 필수 테이블 목록 및 역할
시스템은 PostgreSQL 환경을 기준으로 다음 14개 테이블을 반드시 구성 및 유지해야 합니다.
1. `market_daily_prices` - KRX 주식 일별 가격 정보
2. `listed_stock_history` - 상장 이력 및 거래정지 상태 (생존편향 방지용)
3. `stock_factors` - 계산 완료된 종목별 모멘텀, 가치 등 팩터 스코어
4. `stock_futures_daily` - 개별주식선물 일별 가격 및 미결제약정 (수급 확인용)
5. `index_futures_daily` - 지수선물 가격 및 시장 레짐 데이터 (시장 판단용)
6. `market_regime` - 현재 시장의 위험선호 상태(RISK_ON, NEUTRAL, RISK_OFF)
7. `ai_decisions` - Qwen AI 의 의사결정 원문 및 validator 검증 데이터
8. `orders` - 생성된 주문, 멱등성 키, 브로커 주문번호 및 최종 주문 상태
9. `executions` - 브로커로부터 조회된 실제 체결 상세 내역
10. `positions` - 현재 잔고 및 평균 매입가 정보
11. `portfolio_snapshots` - 자산 총액 및 현금 비중 역사기록
12. `risk_events` - 리스크 한도 초과 및 Kill Switch 기동 내역
13. `audit_logs` - 왜 주문을 내거나 취소했는지의 전략/리스크 인과관계 기록
14. `system_health` - 프로세스 기동 상태, DB 및 API 연결 상태 주기적 하트비트

## 2. 필수 제약조건 및 규칙 (Constraints)
- **주문 식별자 유니크 제약:** `orders` 테이블은 중복 주문 접수를 완벽히 원천 차단할 수 있도록 `client_order_id` 컬럼에 대해 `UNIQUE` 제약조건(혹은 unique index)을 반드시 지녀야 합니다.
- **AI 판단 원문 보존:** `ai_decisions` 테이블에는 AI가 출력한 원문 JSON 전체를 그대로 적재하기 위해 `JSONB` 타입의 컬럼(예: `raw_response`)을 반드시 두고 인덱스 처리하여 보존해야 합니다. (판단 근거 감사용)
- **타임스탬프 표준:** 모든 테이블의 생성/수정 일시 기록 컬럼은 `timestamptz DEFAULT now()` 형식을 사용하여 타임존이 포함된 상태로 저장합니다.
- **체결 상세 유니크 제약 (Architect 계약):** `executions` 테이블은 동일 체결 데이터의 중복 적재를 방지하기 위해 `execution_id` 컬럼에 대해 `UNIQUE` 제약조건(혹은 unique index)을 반드시 지녀야 합니다.
- **잔고 종목 유니크 제약 (Architect 계약):** `positions` 테이블은 종목별 하나의 포지션만을 관리하므로 `symbol` 컬럼에 대해 `UNIQUE` 제약조건(혹은 unique index)을 반드시 지녀야 합니다.

## 3. 핵심 DDL 예시 (SQLAlchemy 2.0 선언 방식)
```python
from sqlalchemy import String, Integer, DateTime, Boolean, JSON, Numeric
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from datetime import datetime, timezone

class Base(DeclarativeBase):
    pass

class Order(Base):
    __tablename__ = "orders"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_intent_id: Mapped[str] = mapped_column(String(50), nullable=False)
    client_order_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    symbol: Mapped[str] = mapped_column(String(6), nullable=False)
    decision: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    price: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)  # CREATED, SUBMITTED...
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
```

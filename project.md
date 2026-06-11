# Project Context

## 현재 목표

한국 주식시장을 대상으로 정량 종목 선별, 매수·매도 타이밍, Qwen 구조화 판단, Risk Guard, OMS, KIS 주문 실행을 단계적으로 구현한다.

## 변경 파일

- `AGENTS.md`: 프로젝트 작업 및 거래 안전 규칙
- `README.md`: 워크트리 목적과 초기 개발 범위
- `docs/quant_ai_stock_selection_trading_automation_concept_v1.md`: 원본 개념 설계서

## 검증 결과

- 기존 대시보드 코드와 분리된 orphan 브랜치 `codex/trading-program`을 사용한다.
- 현재 워크트리에는 자동매매 구현 코드가 없으며 문서만 존재한다.

## 다음 단계

1. Phase 1의 패키지 구조와 도메인 스키마를 정의한다.
2. KRX 데이터 수집 인터페이스와 데이터 품질 검사를 구현한다.
3. Universe Builder와 팩터 엔진을 구현한다.
4. 편향 방지 테스트를 포함한 walk-forward 백테스트 기반을 구축한다.

## 남은 위험

- KRX 및 KIS API의 실제 사용 권한과 호출 제한은 아직 검증하지 않았다.
- OpenRouter 모델 ID와 구조화 출력 지원 여부를 구현 시점에 공식 문서로 확인해야 한다.
- Risk Guard, OMS, reconciliation, kill switch가 완성되기 전에는 실계좌 연결을 금지한다.


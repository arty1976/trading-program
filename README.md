# Quant Trading Program

한국 주식시장용 AI 퀀트 종목 선별 및 자동매매 시스템 구현 워크트리다.

이 브랜치는 기존 `D:\quant_investing`의 교육·백테스트 대시보드와 독립된 깨끗한 구현 공간이다. 시스템 요구사항은 `docs/quant_ai_stock_selection_trading_automation_concept_v1.md`를 기준으로 한다.

## Initial Scope

1. KRX 기반 시장 데이터 계층
2. Universe Builder와 설명 가능한 팩터 엔진
3. 편향을 방지한 백테스트 및 paper trading
4. 시장 레짐과 매수·매도 타이밍 엔진
5. Qwen 구조화 판단과 JSON 검증
6. Risk Guard, OMS, KIS 모의투자 연동

실계좌 주문은 paper trading과 KIS 모의투자 검증, Risk Guard 및 OMS 구현이 완료된 이후에만 검토한다.


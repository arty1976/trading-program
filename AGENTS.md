# Project Instructions

- 먼저 저장소 루트의 `AGENTS.md`, `project.md`, `README.md`를 확인한다.
- 작업 범위와 관련된 파일만 `rg`, `git diff`, `git status` 중심으로 탐색한다.
- 프로젝트 장기 컨텍스트는 개인 메모리가 아니라 `project.md`에 기록한다.
- 컨텍스트가 길어지면 `현재 목표 / 변경 파일 / 검증 결과 / 다음 단계 / 남은 위험` 형식으로 `project.md`를 갱신한다.
- 불명확한 사항은 기존 문서와 코드에서 먼저 근거를 찾는다.
- 아키텍처 변경, 데이터 삭제, 보안, 외부 배포, 실계좌 주문처럼 되돌리기 어려운 결정만 사용자에게 확인한다.

## Trading Safety

- 한국투자증권 API 코드는 공식 저장소 `https://github.com/koreainvestment/open-trading-api`와 공식 API 포털을 참조한다. 구현 전에 `docs/kis_open_api_implementation_reference_v1.md`를 읽고 참조 커밋·파일 경로·TR ID·확인일을 기록한다.
- 공식 샘플의 직접 주문 호출 구조를 그대로 연결하지 않는다. 인증·시세·계좌·주문·WebSocket은 프로젝트 어댑터 경계 안에 두고 주문은 반드시 안전 게이트와 OMS를 거친다.
- 1차 실행 대상은 국내 개별주식 현물이다. 개별주식선물과 지수선물은 읽기 전용 확인·레짐 신호로만 사용한다.
- 별도 Futures OMS, 증거금, 만기·롤오버, 레버리지, 파생계좌 reconciliation이 검증되기 전에는 파생상품 주문 경로를 만들거나 활성화하지 않는다.
- AI는 주문 API를 직접 호출하지 않는다.
- 모든 주문은 Data Quality Guard, AI Decision Validator, Risk Guard, Operator Approval Gate, OMS를 거친다. `LIVE_APPROVAL`에서는 운용자가 수동 승인하고, `LIVE_AUTO`에서는 Live Gate로 승인된 자동화 정책만 자동 통과할 수 있다.
- 기본 실행 모드는 `DRY_RUN`이다. 명시적 승인 없이 `LIVE_APPROVAL` 또는 `LIVE_AUTO`를 구현하거나 활성화하지 않는다.
- 데이터 실패를 난수나 임의 기본값으로 숨기지 않는다. 거래 판단에 필요한 데이터가 불완전하면 `NO_TRADE`로 처리한다.
- Qwen 또는 OpenRouter 장애 시 신규 매수를 금지하고 규칙 기반 청산 보호만 허용한다.
- 모든 주문 의도에는 유효기간과 멱등성 키를 부여하고, 만료되거나 중복된 주문은 거부한다.
- 주문금액은 최근 20일 평균 거래대금 대비 한도를 검사한다. 비중·손실·유동성 수치는 코드 상수가 아니라 검증 가능한 설정 정책으로 관리한다.
- 내부 주문·체결·잔고와 KIS 계좌 상태가 일치하지 않으면 신규 주문을 중단한다.
- WebSocket 체결 이벤트만으로 주문을 확정하지 않고 KIS REST 조회로 주기적·장마감·오류 후 reconciliation을 수행한다.
- DART 부정 공시 차단은 AI 판단보다 우선한다.
- API 키, 계좌번호, 토큰 및 개인 식별 정보는 저장소에 커밋하지 않는다.

## Runtime Safety

- 개발·검증 환경과 실전 운용 환경을 분리한다. 현재 Windows 워크트리는 개발, 테스트, `DRY_RUN`, `PAPER_TRADING` 용도다.
- 모든 거래 시각과 장 운영 판단은 `Asia/Seoul` 기준의 timezone-aware datetime을 사용한다.
- 실행 모드, KIS 환경, 데이터베이스, 계좌·API 키와 리스크 정책은 타입 검증된 환경 설정으로 관리하고 시작 시 fail-closed 검증한다.
- 모의투자와 실전 계정·키·DB를 분리한다. 실행 모드와 KIS 환경이 불일치하면 프로세스를 시작하지 않는다.
- 역할별 장기 실행 프로세스를 분리하고 health 상태를 기록한다. 프로세스 재시작은 주문 재전송을 의미하지 않는다.
- 주문 관련 프로세스 복구 후에는 내부 DB와 KIS 주문·체결·잔고를 대조하기 전까지 신규 주문을 금지한다.
- 로그, 알림, 예외 메시지에서 계좌번호, 토큰, secret을 마스킹한다.
- `LIVE_APPROVAL`과 `LIVE_AUTO`는 안정적인 고정 서버 또는 전용 실행 PC에서만 허용하며 자동 재시작, 모니터링, 백업, kill switch가 준비되어야 한다.

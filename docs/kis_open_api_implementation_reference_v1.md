# 한국투자증권 KIS Open API 구현 참조 규칙 v1

## 1. 공식 참조원

한국투자증권 API 관련 코드는 아래 공식 자료를 기준으로 구현한다.

- 공식 샘플 저장소: <https://github.com/koreainvestment/open-trading-api>
- 공식 API 포털: <https://apiportal.koreainvestment.com>
- 2026-06-11 확인 `main` 커밋: `33e0e1e65cd1c8c8b639531483ec0b327087bab1`

공식 저장소는 별도 공지 없이 변경될 수 있는 참고용 샘플이다. 실제 구현 시에는 사용한 저장소 커밋과 파일 경로를 기록하고, 엔드포인트·TR ID·헤더·요청 필드·응답 코드·호출 제한은 구현 시점의 공식 API 포털과 다시 대조한다.

## 2. 참조 우선순위

1. 인증, 엔드포인트, TR ID, 요청·응답 규격과 호출 제한은 공식 API 포털의 최신 문서를 따른다.
2. Python 호출 구조는 공식 저장소의 동일 기능 샘플을 참조한다.
3. 주문 허용 여부와 실행 순서는 이 프로젝트의 `AGENTS.md`, v2 설계서, Risk Guard, Operator Approval Gate, OMS, Reconciler 계약을 따른다.

공식 샘플이 주문을 직접 호출하더라도 프로젝트 코드에서는 안전 계층을 우회하지 않는다.

## 3. 공식 저장소에서 사용할 영역

- `examples_llm/`: 단일 API 기능, 요청 파라미터, 기능별 `chk_*.py` 검증 흐름 참조
- `examples_user/`: 국내주식 REST·WebSocket 통합 함수와 실행 흐름 참조
- `examples_llm/kis_auth.py`, `examples_user/kis_auth.py`: 토큰, 실전·모의 환경 전환, 공통 호출, WebSocket 인증 구조 참조
- `examples_llm/domestic_stock/`, `examples_user/domestic_stock/`: 1차 제품인 국내 개별주식 현물 기능만 참조
- `docs/convention.md`: 공식 샘플의 함수·파라미터 작성 관례 참조

`domestic_futureoption` 주문 예제는 읽기 전용 조사 외에는 구현에 사용하지 않는다. 현재 단계에서 파생상품 주문 경로를 만들지 않는다.

## 4. 프로젝트 적용 원칙

- 공식 저장소 전체를 애플리케이션 코드에 복사하거나 런타임 의존성으로 직접 묶지 않는다.
- 인증, 시세, 계좌 조회, 주문, WebSocket을 프로젝트 내부 인터페이스와 어댑터로 분리한다.
- 공식 샘플의 `kis_devlp.yaml` 비밀값 구조를 저장소에 복사하지 않는다. 현재 프로젝트의 타입 검증된 `.env` 설정과 secret 관리 정책을 유지한다.
- 실전과 모의 앱키·계좌·토큰 캐시를 분리하고 `KIS_ENV`와 실행 모드 불일치를 fail-closed로 차단한다.
- 토큰 발급은 동시성 잠금과 캐시를 적용한다. 토큰 또는 호출 제한 수치는 코드 상수로 고정하지 않고 공식 문서를 확인한 설정 정책으로 관리한다.
- WebSocket은 시세와 체결 이벤트 수신에 사용하되 주문·체결의 최종 확정은 REST 조회와 reconciliation으로 수행한다.
- 주문 API는 AI·전략 코드에서 직접 호출하지 않는다. OMS 내부 KIS 주문 어댑터만 호출할 수 있다.
- 응답 원문에서 계좌번호, 토큰, secret을 마스킹하고 감사에 필요한 브로커 주문번호·TR ID·응답 코드만 구조화해 보존한다.

## 5. API별 추적성 기록

KIS 기능을 추가하는 변경에는 다음 정보를 코드 주석이 아니라 테스트 또는 구현 문서에 남긴다.

```text
기능명
공식 API 포털 문서 확인일
공식 저장소 커밋
참조한 examples_llm/examples_user 파일 경로
REST 엔드포인트 또는 WebSocket 채널
TR ID와 실전·모의 환경별 차이
필수 헤더와 요청 필드
프로젝트 도메인 모델로의 응답 매핑
페이지네이션·연속조회 처리
호출 제한·재시도·백오프 정책
오류 코드와 fail-closed 동작
stub/fixture, kis_virtual 검증 결과
```

## 6. 구현 순서

1. 공식 샘플과 API 포털에서 대상 기능을 확인하고 참조 커밋·경로를 기록한다.
2. 프로젝트 도메인 인터페이스와 응답 모델을 먼저 정의한다.
3. 네트워크 없는 stub·fixture 테스트로 정상·오류·호출 제한·토큰 만료를 검증한다.
4. `dry_run`과 `paper_trading`에서는 주문 전송 없는 어댑터를 사용한다.
5. 별도 승인 후 `kis_virtual`에서 조회, WebSocket, 주문·정정·취소, 부분체결, reconciliation을 검증한다.
6. Live Gate를 모두 통과하기 전에는 실전 주문 어댑터를 활성화하지 않는다.

## 7. 최소 검증 범위

- 실전·모의 환경별 인증과 URL/TR ID 선택
- 토큰 캐시, 만료, 동시 재발급 방지, 발급 실패 시 신규 주문 차단
- REST 성공·오류 응답과 연속조회 처리
- WebSocket 재연결·재구독·중복 이벤트 처리
- 주문·정정·취소의 멱등성 및 브로커 주문번호 매핑
- 부분체결·거부·만료·네트워크 타임아웃 후 reconciliation
- 호출 제한 응답에 대한 제한된 재시도와 신규 주문 fail-closed
- 로그와 예외의 계좌번호·앱키·토큰 마스킹

---
name: codegen-standards
description: "Python 3.12, Pydantic v2, SQLAlchemy 2.0 코딩 표준 및 Asia/Seoul 타임존 규칙 가이드. 무소음 예외 차단 및 구조화된 로깅 모범 코드를 제시합니다."
---

# Skill: Codegen Standards

본 문서는 Qwen 에이전트들이 코드 작성 시 준수해야 하는 파이썬 코딩 표준 및 패키지 개발 지침입니다.

## 1. 핵심 동작 원칙 (Core Rules)
- **Python 3.12 문법:** Type Hinting(PEP 604 신규 유니온 연산자 `X | Y` 등)을 철저히 사용하고, `async/await` 비동기 문법을 일관되게 활용합니다.
- **Pydantic v2:** Pydantic v2 규칙에 따라 모델을 정의하고 데이터 검증을 수행합니다. (`model_validator`, `field_validator` 등 데코레이터 적용)
- **SQLAlchemy 2.0:** 모든 DB 질의는 2.0 스타일 명시적 선언 방식(`select(Model).where(...)`)을 사용하며, 비동기 세션(`AsyncSession`) 처리를 기본으로 합니다.
- **예외 차단 (No Silent Except):** 비즈니스 로직 및 외부 연동 계층에서 에러를 단순 로그 출력으로 감추거나 묵살해서는 절대 안 됩니다. 오류 상황에서는 예외 객체를 `raise`하여 호출 체인 및 오케스트레이터가 인지할 수 있도록 보장하십시오.

## 2. 시간 규칙 (Timezone & Calendar)
- 모든 시각 데이터는 `zoneinfo.ZoneInfo("Asia/Seoul")` 기반의 timezone-aware datetime이어야 합니다.
- **올바른 예:**
  ```python
  from datetime import datetime
  from zoneinfo import ZoneInfo
  
  seoul_tz = ZoneInfo("Asia/Seoul")
  now_seoul = datetime.now(seoul_tz)
  ```
- **잘못된 예:**
  ```python
  from datetime import datetime
  now_naive = datetime.now()  # 타임존 정보 누락
  ```

## 3. 구조화 로깅 예제 (Masking Logger)
- 민감 정보를 자동으로 마스킹하는 로그 래퍼 패턴을 사용합니다.
- **mask_string 비문자열 처리 계약 (Architect 계약):** `mask_string(text)` 함수는 문자열 이외의 타입(예: `123`, `None`)이 인자로 들어올 경우, 즉시 문자열 변환(`str(text)`)을 거쳐 마스킹 패턴 매칭을 진행하고 결과를 문자열로 반환해야 합니다.
- **get_logger 파라미터 호환성 계약 (Architect 계약):** `get_logger()` 함수는 다양한 호출부 호환을 위해 로그 레벨 설정 인자로 `level`과 `log_level`을 모두 지원하며, `level` 인자가 주어질 경우 `log_level`보다 우선하여 적용됩니다.
- **모범 코드 예시:**
  ```python
  import logging
  import re
  
  class MaskingFormatter(logging.Formatter):
      def __init__(self, fmt=None, datefmt=None, style='%'):
          super().__init__(fmt, datefmt, style)
          # 계좌번호(예: 12345678-01) 및 API Secret 패턴 탐색
          self.mask_patterns = [
              (re.compile(r'\d{8}-\d{2}'), '********-**'),
              (re.compile(r'(secret|appkey|token)["\']?\s*:\s*["\']?([a-zA-Z0-9_\-]+)["\']?', re.IGNORECASE), r'\1: "********"')
          ]
  
      def format(self, record):
          original_msg = super().format(record)
          for pattern, repl in self.mask_patterns:
              original_msg = pattern.sub(repl, original_msg)
          return original_msg
  ```

# Swift Claim

여행자보험 보험금 즉시지급 흐름을 역할별 MSA로 재현한 프로젝트입니다.
해외여행자보험의 항공기 지연, 수하물 지연/분실 담보를 대상으로 청구 접수부터 보장 판단, 보험금 산정, 지급 처리까지의 흐름을 Kafka 기반 비동기 아키텍처로 구성합니다.

## 핵심 목표

- 접수, 사정/계산, 지급을 독립 서비스로 분리한 MSA 구조 구현
- Kafka 이벤트로 청구 라이프사이클 연결
- DB per Service를 통한 서비스 간 결합도 축소
- 전략 패턴 기반 보험금 계산기 구현
- LLM 서류 정보 추출과 약관 RAG 기반 보장 판단 적용
- Circuit Breaker로 외부 AI/RAG 장애 격리

## 도메인 범위

이 프로젝트는 해외여행자보험 중 다음 2개 담보만 다룹니다.

| 담보 | 설명 | 지급 방식 |
|---|---|---|
| 항공기 지연 | 항공편 지연 시간에 따라 보험금 지급 여부 판단 | 구간별 정액 지급 |
| 수하물 지연/분실 | 수하물 지연 시간 또는 분실 신고 금액 기준 판단 | 정액 또는 한도형 지급 |

실제 보험 시스템의 전체 기능을 구현하기보다, 보상 서버에서 중요한 경계 식별, 비동기 처리, 보장 판단, 계산 확장성을 작은 범위에서 보여주는 것이 목적입니다.

## 시스템 구성

```text
Client
  |
  v
API Gateway
  |
  v
claim-channel
  |
  | claim.received
  v
Kafka
  |
  v
claim-core
  |
  | claim.approved
  v
Kafka
  |
  v
payment-consumer
```

## 서비스 역할

### claim-channel

청구 접수 채널 서비스입니다.

- `POST /claims` 청구 접수 API 제공
- 사용자, 담보, 서류 JSON 수신
- 접수 원본 저장
- 청구 상태를 `RECEIVED`로 생성
- `claim.received` 이벤트 발행

저장소: `channel_db`

### claim-core

보장 판단과 보험금 계산을 담당하는 핵심 서비스입니다.

- `claim.received` 이벤트 소비
- LLM을 이용한 서류 정보 추출
- 약관 RAG 검색을 통한 보장/면책 판단
- 담보별 계산기 전략 패턴으로 지급액 산정
- 승인 시 `claim.approved` 이벤트 발행
- 미보장 또는 면책 시 `REJECTED`로 종료

저장소: `core_db`

### payment-consumer

승인된 청구의 지급 후처리를 담당합니다.

- `claim.approved` 이벤트 소비
- 지급 로그 생성
- 지급 상태를 `PAID`로 전이
- 알림은 로그로 단순화

저장소: `payment_db`

## 청구 상태 전이

```text
RECEIVED -> ADJUDICATING -> APPROVED -> PAID
                         |
                         v
                      REJECTED
```

| 상태 | 의미 | 담당 서비스 |
|---|---|---|
| `RECEIVED` | 청구 접수 완료 | claim-channel |
| `ADJUDICATING` | 서류 추출 및 보장 판단 중 | claim-core |
| `APPROVED` | 보장 확정 및 지급액 산정 완료 | claim-core |
| `REJECTED` | 면책 또는 미보장 | claim-core |
| `PAID` | 지급 완료 | payment-consumer |

## Kafka 토픽

| 토픽 | 발행 서비스 | 구독 서비스 | 주요 페이로드 |
|---|---|---|---|
| `claim.received` | claim-channel | claim-core | `claimId`, `userId`, `coverage`, `document` |
| `claim.approved` | claim-core | payment-consumer | `claimId`, `payoutAmount`, `formula` |

거절된 청구는 별도 이벤트 없이 `claim-core`에서 `REJECTED` 상태로 종료합니다.

## 주요 도메인 모델

```java
public enum CoverageType {
    FLIGHT_DELAY,
    BAGGAGE
}

public enum ClaimStatus {
    RECEIVED,
    ADJUDICATING,
    APPROVED,
    REJECTED,
    PAID
}
```

청구 접수 원본은 `claim-channel`에 저장하고, 서류에서 추출된 사고 정보와 사정 결과는 `claim-core`에서 관리합니다.

## 보험금 계산기

보험금 계산은 담보별 전략 패턴으로 분리합니다.

```java
public interface Calculator {
    CoverageType coverage();
    boolean supports(ClaimContext ctx);
    BigDecimal calculate(ClaimContext ctx);
    String formula(ClaimContext ctx);
}
```

구현체 예시:

- `FlightDelayCalculator`: 항공기 지연 시간에 따른 구간별 정액 산정
- `BaggageCalculator`: 수하물 지연 정액 지급 또는 분실 신고금액 한도 산정

`CalculatorResolver`가 청구 컨텍스트에 맞는 계산기를 찾아 위임합니다.
담보가 늘어날 경우 기존 계산기를 수정하지 않고 새 구현체를 추가하는 방식으로 확장합니다.

## AI 보장 판단

`claim-core`는 AI를 두 가지 역할로 나누어 사용합니다.

| 역할 | 내용 |
|---|---|
| 서류 정보 추출 | 청구 서류 JSON에서 항공편, 지연 시간, 신고 금액 등 구조화된 사고 정보 추출 |
| 보장 판단 | 약관 RAG 검색 결과와 사고 정보를 바탕으로 보장/면책 여부 및 근거 생성 |

초기 구현은 Spring AI 기반 LLM 호출과 RAG로 구성하고, 확장 목표로 Hermes Agent를 보장 판단 두뇌로 교체할 수 있도록 설계합니다.

## 장애 격리

- `claim-core`의 LLM/RAG 호출 구간에 Resilience4j Circuit Breaker 적용
- AI 서비스 장애 시 청구를 잃지 않고 `ADJUDICATING` 상태로 보류
- `payment-consumer` 장애 시 `claim.approved` 이벤트는 Kafka에 남아 복구 후 재처리
- 외부 시스템 장애가 전체 청구 접수 흐름으로 전파되지 않도록 격리

## 기술 스택

- Java 21
- Spring Boot
- Spring Kafka
- Spring Cloud Gateway
- Resilience4j
- Spring AI
- Kafka
- DB per Service

## 구현 우선순위

1. 3개 서비스 스켈레톤 구성
2. API Gateway, Kafka, DB per Service 인프라 구성
3. 청구 접수부터 지급까지 빈 happy path 관통
4. `claim-core` 계산기 전략 패턴 구현
5. 약관 RAG와 LLM 서류 추출 통합
6. Circuit Breaker와 재처리 흐름 보강
7. ADR, 아키텍처 다이어그램, 운영/테스트 문서 정리

## 설계 결정

- 역할 응집도를 기준으로 `claim-channel`, `claim-core`, `payment-consumer`를 분리합니다.
- 서비스별 독립 DB를 사용해 배포와 장애 영향을 격리합니다.
- BRMS 대신 전략 패턴 계산기를 사용해 담보 확장성을 확보합니다.
- 약관을 코드에 하드코딩하지 않고 RAG로 조회하여 판단 근거를 남깁니다.
- AI 모델은 서류 추출과 보장 판단 역할을 분리해 사용합니다.

## 제외 범위

- 실제 OCR 및 이미지 처리
- S3, Lambda 기반 문서 파이프라인
- 실제 계좌 이체
- 담당자 배당, 사고 조사, 멀티 상품 처리
- 복잡한 인증/인가

서류는 JSON 텍스트로 단순화하고, 지급은 상태 변경과 로그 기록으로 대체합니다.

## 참고 문서

- [DESIGN.md](DESIGN.md): 전체 설계 문서

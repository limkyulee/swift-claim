# 여행자보험 보험금 즉시지급 MSA — 설계 문서

> 직접 가입·이용해 본 해외여행보험의 보상 흐름을 학습 주제로, 청구 접수 → 보장 판단 → 산정 → 지급의 도메인 경계를 식별하고 MSA로 설계한다.
> 핵심: **처음부터 역할별 서비스 MSA로 구현**한다. "모놀리식을 점진적으로 분리"하는 경계 식별 역량은 코드가 아니라 ADR로 남긴다 — 거대 모놀리식을 어떤 기준으로 나눌 것인가.
>
> 본 문서는 구현 전 설계 기준(Single Source of Truth)이며, 각 항목의 상태를 명시한다: ✅ 구현 완료 / 🔨 구현 중 / 📐 설계 단계

---

## 1. 확정 스펙 한눈에

| 항목 | 내용 |
|---|---|
| 도메인 | 해외여행자보험 |
| 담보 2개 | ① 항공기 지연(정액·구간별) ② 수하물 지연·분실(정액·한도형) |
| 서비스 | `claim-channel` / `claim-core` / `payment-consumer` + `embedding-daemon` |
| 비동기 | Kafka 2 토픽 (+ 보상 이벤트 1) |
| 저장소 | DB per Service — 단일 PostgreSQL 인스턴스 위 서비스별 스키마 분리(ADR-2), PgVector 동일 인스턴스 |
| 인프라 | API Gateway + Circuit Breaker |
| AI | LLM 서류 추출 + 약관 RAG 보장판단 (Spring AI 확정 — ADR-4) |
| 스택 | Java 21, Spring Boot, Spring Kafka, Spring Cloud Gateway, Resilience4j, Spring AI, Python, bge-m3(Ollama), PgVector |

---

## 2. 도메인 용어 (메뉴판 비유)

- **담보(Coverage)**: 보험이 "무엇을 얼마까지" 보장하는지의 항목. (항공지연, 수하물)
- **약관(Terms)**: 담보의 상세 규칙 + **면책**(보장하지 않는 경우).
- **보장 판단(Adjudication / 사정)**: "이 청구가 약관상 보장 대상이고 면책이 아닌가"를 판정. → **약관 RAG 자리**
- **계산(산정)**: 보장된다면 지급액 산출. → **전략 패턴 계산기 자리**

---

## 3. 청구 라이프사이클 (상태 전이)

```text
RECEIVED ──▶ ADJUDICATING ──▶ APPROVED ──▶ PAID
                    │              │
                    └──▶ REJECTED  └──▶ PAYMENT_FAILED (Saga 보상, ADR-5)
```

| 상태 | 의미 | 담당 |
|---|---|---|
| `RECEIVED` | 접수 완료, 이벤트 발행됨 | claim-channel |
| `ADJUDICATING` | 서류 추출 + 보장 판단 중 | claim-core |
| `APPROVED` | 보장 확정 + 지급액 계산 완료 | claim-core |
| `REJECTED` | 면책 또는 미보장 | claim-core |
| `PAID` | 지급 완료 | payment-consumer |
| `PAYMENT_FAILED` | 지급 실패 — 보상 이벤트로 전이, 재시도 대상 | claim-core |

---

## 4. 서비스 경계

### `embedding-daemon` (약관 임베딩 파이프라인) — 1차 구현 모듈 🔨
- 약관 문서 업로드를 트리거로 동작 (폴링·큐 아님)
- 파싱/청킹 → bge-m3(Ollama) 임베딩 → PgVector 적재 → 유사도 검색 스크립트로 E2E 검증
- 임베딩 실패 시 재처리 3회
- 사내 운영 서비스에서 개발한 임베딩 데몬과 동일 구조의 공개 재구현 (구현 우선 근거는 ADR-7)
- **스택**: Python / **저장소**: PgVector

### `claim-channel` (접수 채널) 📐
- 청구 접수 API 제공 (`POST /claims`)
- 서류(초기 범위에서는 JSON 텍스트로 단순화) 수신
- 청구 저장 후 `claim.received` 이벤트 발행
- **DB**: `channel` 스키마 — 접수 원본, 상태 조회용

### `claim-core` (사정 + 계산) — 프로젝트의 심장 📐
- `claim.received` 소비
- ① 서류 정보 추출(LLM): 항공편·지연시간 / 수하물 지연시간·신고금액 파싱
- ② 보장 판단: 약관 RAG 검색 → 보장/면책 판정
- ③ 계산: 전략 패턴 계산기로 지급액 산출
- 판정 결과에 따라 `claim.approved` 발행 또는 상태 `REJECTED`
- `payment.failed` 소비 시 상태 보상 처리(Saga)
- **DB**: `core` 스키마 — 사정 결과, 계산 근거

### `payment-consumer` (지급) 📐
- `claim.approved` 소비
- 지급 처리(초기 범위에서는 상태 변경 + 지급 로그) + 알림(로그)
- 성공 시 `PAID` 전이, 실패 시 `payment.failed` 발행
- **DB**: `payment` 스키마 — 지급 내역

---

## 5. 도메인 모델 (스케치)

```java
public enum CoverageType { FLIGHT_DELAY, BAGGAGE }
public enum ClaimStatus { RECEIVED, ADJUDICATING, APPROVED, REJECTED, PAID, PAYMENT_FAILED }

// 청구 (claim-channel)
public record Claim(
    String claimId,
    String userId,
    CoverageType coverage,
    ClaimStatus status,
    ClaimDocument document,   // 접수 시 첨부된 서류(JSON)
    Instant receivedAt
) {}

// 서류에서 추출된 사고 정보 (claim-core, LLM 파싱 결과)
public record ClaimContext(
    CoverageType coverage,
    Integer delayMinutes,      // 항공지연: 지연 분
    BigDecimal declaredAmount, // 수하물: 신고 금액
    String flightNo,
    Instant occurredAt
) {}

// 사정 결과 (claim-core)
public record Adjudication(
    String claimId,
    boolean covered,           // 보장 여부
    String reason,             // 판단 근거 (약관 조항 인용)
    BigDecimal payoutAmount,   // 지급액 (covered=true일 때)
    String formula             // 계산식 (감사/설명용)
) {}
```

---

## 6. 계산기 — 전략 패턴 (핵심 어필 포인트)

> **왜 전략 패턴?** 담보가 늘어나도(항공지연 → 수하물 → 의료비 …) 기존 코드 수정 없이 계산기 구현체만 추가한다 (OCP). 외부 룰 엔진(BRMS)을 쓰지 않는 이유는 ADR-3.

```java
public interface Calculator {
    CoverageType coverage();                 // 담당 담보
    boolean supports(ClaimContext ctx);      // 처리 가능 여부
    BigDecimal calculate(ClaimContext ctx);  // 지급액 산출
    String formula(ClaimContext ctx);        // 계산식 (감사 로그용)
}

// 구현체 1: 항공지연 — 구간별 정액
public class FlightDelayCalculator implements Calculator {
    // 예: 2h~4h → 50,000 / 4h 이상 → 100,000
}

// 구현체 2: 수하물 지연·분실 — 정액(한도)
public class BaggageCalculator implements Calculator {
    // 예: 지연 → 100,000 정액 / 분실 → min(신고금액, 한도)
}
```

`CalculatorResolver`가 `supports()`로 맞는 구현체를 찾아 위임한다.
지급 기준 수치(50,000 / 4h 등)는 **약관에서 온다** → RAG로 검색해 계산기에 주입하면 "약관 → 판단 → 계산"이 한 줄로 연결된다.

---

## 7. 보장 판단 (약관 RAG, Spring AI 확정)

**흐름**
1. 약관 문서(항공지연·수하물 조항)를 embedding-daemon으로 임베딩해 PgVector에 적재
2. 청구가 오면 관련 조항을 RAG 검색 (예: "항공기 지연 보상 기준")
3. 검색된 약관 + 사고 정보로 보장/면책 판정 + 근거(`reason`, 약관 조항 인용) 생성

**"AI 여러 개"의 근거**
- 서류 정보 추출 = 경량/구조화 특화 모델
- 보장 판단 = 추론 특화 모델 + RAG
- → "왜 역할별로 모델을 나눴나"가 그대로 ADR + 면접 답변

**범용 에이전트(Hermes Agent) 통합 계획은 폐기** — 근거는 ADR-4.

---

## 8. Kafka 토픽

| 토픽 | 발행 | 구독 | 페이로드 |
|---|---|---|---|
| `claim.received` | claim-channel | claim-core | claimId, userId, coverage, document |
| `claim.approved` | claim-core | payment-consumer | claimId, payoutAmount, formula |
| `payment.failed` | payment-consumer | claim-core | claimId, failReason (Saga 보상용) |

거절(`REJECTED`)은 이벤트 없이 claim-core에서 상태 종료 + 알림.

---

## 9. 정합성과 장애 격리

### Saga — 지급 정합성 (ADR-5) 📐
- 승인(claim-core)과 지급(payment-consumer)은 DB가 분리되어 단일 `@Transactional`이 성립하지 않는다.
- 지급 실패 시 `payment.failed` 보상 이벤트로 상태를 `PAYMENT_FAILED`로 전이 후 재시도 정책 적용.
- 오케스트레이터 없이 Choreography(이벤트 연쇄)로 시작 — 서비스 3개 규모에서 오케스트레이터는 과설계.

### Circuit Breaker — 장애 격리 (ADR-6) 📐
- claim-core → (LLM/RAG 호출) 구간에 **Resilience4j Circuit Breaker + Timeout** 적용.
- LLM 서비스 장애 시 청구를 잃지 않고 `ADJUDICATING` 상태로 보류 → 재처리.
- payment-consumer 장애 시 `claim.approved` 이벤트는 Kafka에 남아 있어 복구 후 재소비.

---

## 10. 구현 로드맵 (Phase)

| Phase | 내용 | 상태 |
|---|---|---|
| 1 | embedding-daemon E2E — 약관 업로드 → 청킹 → 임베딩 → PgVector 적재 → 유사도 검색 확인 | 🔨 |
| 2 | 3서비스 스켈레톤 + Kafka happy path 관통(보장 판단은 하드코딩 임시 통과) → 전략 패턴 계산기 2종 + 상태 전이 | 📐 |
| 3 | 약관 RAG 보장 판단 + 서류 추출(LLM) 통합, Saga 보상 흐름, Circuit Breaker(LLM 강제 다운 → 청구 보류 확인) | 📐 |

> Phase 2의 원칙: **빈 흐름을 먼저 관통**시킨다. 서비스 3개가 통신하고 이벤트가 흐르는 것부터 확인해야, 도메인·AI를 각 서비스에 안전하게 얹을 수 있다.

---

## 11. ADR (설계 결정 기록)

- **ADR-1. 역할별로 서비스 경계를 나눈다** — 접수(채널)·사정/계산(코어)·지급(후처리)은 변경 이유와 생명주기가 다르다(역할 응집도). 실무의 거대 모놀리식을 분리할 때도 같은 기준을 적용한다.
- **ADR-2. DB per Service, 물리 인프라는 단순화** — 서비스마다 독립 스키마로 결합도를 낮추고 배포를 격리한다. 학습 프로젝트이므로 물리 DB는 단일 PostgreSQL 인스턴스(docker-compose) 위 스키마 분리로 단순화 — 논리적 소유권 분리(남의 스키마를 만지지 않음)가 지켜지면 개념 증명은 충분하며, 최소 구현 복잡도 원칙을 따른다. PgVector도 동일 인스턴스를 사용한다.
- **ADR-3. BRMS 대신 전략 패턴 계산기** — 외부 룰 엔진의 종속성·비용·개발문화 영향을 피하고, OCP로 담보 확장에 대응한다.
- **ADR-4. 보장 판단은 Spring AI + RAG (Hermes Agent 폐기)** — 약관을 코드에 하드코딩하지 않고 RAG로 조회하며, 판단 근거를 남겨 규제/감사에 대응한다. 범용 에이전트(Hermes Agent) 통합 계획은 폐기: ① 보험 보장 판단은 판단 과정의 감사 추적이 필수인데 범용 에이전트는 판단 통제·감사가 어렵다 ② Spring 서비스에 내장하는 구성요소가 아닌 독립 실행형 앱이다 ③ 기존에 검증한 Spring AI 스택과의 일관성을 유지한다. 기각한 대안도 기록으로 남긴다.
- **ADR-5. 지급 정합성은 Saga (Choreography)** — 분산 환경에서 2PC 대신 보상 트랜잭션으로 실패를 되돌린다. 서비스 3개 규모에서 오케스트레이터는 과설계이므로 이벤트 연쇄로 시작하고, 흐름이 복잡해지면 오케스트레이션 전환을 검토한다.
- **ADR-6. 장애 격리는 Resilience4j** — 외부 의존(LLM, 지급) 호출에 Circuit Breaker + Timeout. 판단·지급이 외부 지연에 전파되지 않도록 격리한다.
- **ADR-7. 임베딩 파이프라인을 1차 구현 모듈로 선정** — ① 사내 운영 서비스에서 개발한 임베딩 데몬과 동일 구조의 공개 재구현으로, 검증된 설계를 빠르게 옮길 수 있다 ② RAG 보장 판단의 선행 의존성이다 ③ 독립 실행 가능해 서비스 간 흐름 없이도 완결된 결과물이 된다.

---

## 12. 범위 밖 (의도적으로 뺀 것)

- 실제 OCR(TrOCR)·S3·Lambda 이미지 처리 → 서류는 JSON 텍스트로 단순화
- 실제 계좌이체 → 지급은 상태 변경 + 로그
- 담당자 배당·사고조사·담보 N개·멀티 상품
- 복잡한 인증(간단한 JWT 통과만)
- 운영 모니터링 스택 (설계 노트로만 남김)
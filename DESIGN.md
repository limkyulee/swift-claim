# 여행자보험 보험금 즉시지급 MSA — 설계 문서

> 카카오페이손해보험 보상서버 경험용
> 컨셉: 보상서버팀의 예상 구조(`claim-channel` / `claim-core` / `margarine`)를 미니어처로 재현.
> 핵심: **처음부터 역할별 3서비스 MSA로 구현**한다. 공고의 "모놀리식과 MSA가 공존하는 환경에서 점진적으로 분리"에 대한 이해는 코드가 아니라 ADR로 남긴다 — 실무의 거대 모놀리식을 어떤 경계 기준으로 나눌 것인가(경계 식별 역량).

---

## 1. 확정 스펙 한눈에

| 항목 | 내용 |
|---|---|
| 도메인 | 해외여행자보험 |
| 담보 2개 | ① 항공기 지연(정액·구간별) ② 수하물 지연·분실(정액·한도형) |
| 서비스 | `claim-channel` / `claim-core` / `payment-consumer` |
| 비동기 | Kafka 2 토픽 |
| 저장소 | DB per Service |
| 인프라 | API Gateway + Circuit Breaker |
| AI | LLM 서류 추출 + 약관 RAG 보장판단 (→ Hermes 교체는 스트레치) |
| 스택 | Java 21, Spring Boot, Spring Kafka, Spring Cloud Gateway, Resilience4j, Spring AI |

---

## 2. 도메인 용어 (메뉴판 비유)

- **담보(Coverage)**: 보험이 "무엇을 얼마까지" 보장하는지의 항목. (항공지연, 수하물)
- **약관(Terms)**: 담보의 상세 규칙 + **면책**(보장하지 않는 경우).
- **보장 판단(Adjudication / 사정)**: "이 청구가 약관상 보장 대상이고 면책이 아닌가"를 판정. → **약관 RAG + Hermes 자리**
- **계산(산정)**: 보장된다면 지급액 산출. → **전략 패턴 계산기 자리**

---

## 3. 청구 라이프사이클 (상태 전이)

```text
RECEIVED ──▶ ADJUDICATING ──▶ APPROVED ──▶ PAID
                    │
                    └──▶ REJECTED
```

| 상태 | 의미 | 담당 |
|---|---|---|
| `RECEIVED` | 접수 완료, 이벤트 발행됨 | claim-channel |
| `ADJUDICATING` | 서류 추출 + 보장 판단 중 | claim-core |
| `APPROVED` | 보장 확정 + 지급액 계산 완료 | claim-core |
| `REJECTED` | 면책 또는 미보장 | claim-core |
| `PAID` | 지급 완료 | payment-consumer |

---

## 4. 서비스 경계

### `claim-channel` (접수 채널)
- 청구 접수 API 제공 (`POST /claims`)
- 서류(2일 범위에서는 JSON 텍스트로 단순화) 수신
- 청구 저장 후 `claim.received` 이벤트 발행
- **DB**: `channel_db` — 접수 원본, 상태 조회용

### `claim-core` (사정 + 계산) — 프로젝트의 심장
- `claim.received` 소비
- ① 서류 정보 추출(LLM): 항공편·지연시간 / 수하물 지연시간·신고금액 파싱
- ② 보장 판단: 약관 RAG 검색 → 보장/면책 판정
- ③ 계산: 전략 패턴 계산기로 지급액 산출
- 판정 결과에 따라 `claim.approved` 발행 또는 상태 `REJECTED`
- **DB**: `core_db` — 사정 결과, 계산 근거, 약관 벡터

### `payment-consumer` (지급)
- `claim.approved` 소비
- 지급 처리(2일 범위에서는 상태 변경 + 지급 로그) + 알림(로그)
- 상태 `PAID`로 전이
- **DB**: `payment_db` — 지급 내역

---

## 5. 도메인 모델 (스케치)

```java
public enum CoverageType { FLIGHT_DELAY, BAGGAGE }
public enum ClaimStatus { RECEIVED, ADJUDICATING, APPROVED, REJECTED, PAID }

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
    Integer delayMinutes,     // 항공지연: 지연 분
    BigDecimal declaredAmount, // 수하물: 신고 금액
    String flightNo,
    Instant occurredAt
) {}

// 사정 결과 (claim-core)
public record Adjudication(
    String claimId,
    boolean covered,          // 보장 여부
    String reason,            // 판단 근거 (약관 조항 인용)
    BigDecimal payoutAmount,  // 지급액 (covered=true일 때)
    String formula            // 계산식 (감사/설명용)
) {}
```

---

## 6. 계산기 — 전략 패턴 (핵심 어필 포인트)

> 카카오페이가 BRMS 대신 직접 만든 "보험금 계산기" 설계를 여행자보험으로 재현.
> **왜 전략 패턴?** 담보가 늘어나도(항공지연 → 수하물 → 의료비 …) 기존 코드 수정 없이 계산기 구현체만 추가한다 (OCP).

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
    // supports: ctx.coverage() == FLIGHT_DELAY
}

// 구현체 2: 수하물 지연·분실 — 정액(한도)
public class BaggageCalculator implements Calculator {
    // 예: 지연 → 100,000 정액 / 분실 → min(신고금액, 한도)
    // supports: ctx.coverage() == BAGGAGE
}
```

`CalculatorResolver`가 `supports()`로 맞는 구현체를 찾아 위임한다.
지급 기준 수치(50,000 / 4h 등)는 **약관에서 온다** → RAG로 검색해 계산기에 주입하면 "약관 → 판단 → 계산"이 한 줄로 연결된다.

---

## 7. 보장 판단 (약관 RAG + Hermes)

**흐름**
1. 약관 문서(항공지연·수하물 조항)를 임베딩해 벡터 DB에 적재
2. 청구가 오면 관련 조항을 RAG 검색 (예: "항공기 지연 보상 기준")
3. 검색된 약관 + 사고 정보로 보장/면책 판정 + 근거 생성

**리스크 관리 (순서 고정)**
- 1단계: 일반 LLM 호출(Spring AI) + RAG 로 보장 판단 완성 → **여기까지가 코어**
- 2단계(스트레치): 판단 두뇌를 **Hermes Agent**로 교체. Hermes가 tool use로 약관 조회·면책 체크를 수행. 막히면 1단계가 그대로 살아있어 프로젝트는 안 죽는다.

**"AI 여러 개"의 근거**
- 서류 정보 추출 = 경량/구조화 특화 모델
- 보장 판단 = 추론 특화 모델(+RAG/Hermes)
- → "왜 역할별로 모델을 나눴나"가 그대로 ADR + 면접 답변

---

## 8. Kafka 토픽

| 토픽 | 발행 | 구독 | 페이로드 |
|---|---|---|---|
| `claim.received` | claim-channel | claim-core | claimId, userId, coverage, document |
| `claim.approved` | claim-core | payment-consumer | claimId, payoutAmount, formula |

거절(`REJECTED`)은 이벤트 없이 claim-core에서 상태 종료 + 알림.

---

## 9. Circuit Breaker / 장애 격리

- claim-core → (LLM/RAG 호출) 구간에 **Resilience4j Circuit Breaker** 적용.
- LLM 서비스 장애 시 청구를 잃지 않고 `ADJUDICATING` 상태로 보류 → 재처리.
- payment-consumer 장애 시 `claim.approved` 이벤트는 Kafka에 남아 있어 복구 후 재소비.
- **면접 연결**: "외부 시스템 장애가 서비스 전체로 전파되지 않게 격리" = 규리님 API Gateway 실무 경험과 동일한 결.

---

## 10. 2일 타임라인

### Day 1 — MSA 골격을 세우고 도메인을 채운다
- **오전**: 3서비스 스켈레톤(`claim-channel` / `claim-core` / `payment-consumer`) + API Gateway + Kafka 2 토픽 + DB per service 인프라 세팅. 접수 → 이벤트 → 지급까지 **빈 흐름(happy path)을 먼저 관통**시킨다 (보장 판단은 하드코딩으로 임시 통과).
- **오후**: `claim-core` 도메인 로직 — 계산기 전략 패턴 2 구현체 + 상태 전이 완성. 서비스 간 통신·직렬화 안정화. `ADR-1`(경계 식별) 작성.

### Day 2 — AI를 붙이고 장애를 견디게 만든다
- **오전**: 약관 RAG + LLM 보장 판단을 `claim-core`에 통합. 서류 정보 추출(LLM) 연결.
- **오후**: Circuit Breaker 적용(LLM 강제 다운 → 청구 보류 확인). 여유 시 보장 판단을 Hermes로 교체. README + 아키텍처 다이어그램 + ADR 마무리.

> 처음부터 MSA로 가되, Day 1 오전에 **빈 흐름을 먼저 관통**시키는 게 핵심이다. 서비스 3개가 서로 통신하고 이벤트가 흐르는 것부터 확인해야, 이후 도메인·AI를 각 서비스에 안전하게 얹을 수 있다.

---

## 11. ADR (설계 결정 기록)

- **ADR-1. 역할별로 서비스 경계를 나눈다** — 접수(채널)·사정/계산(코어)·지급(후처리)은 변경 이유와 생명주기가 다르다. 카카오페이 보상팀이 거대 모놀리식을 `claim-channel`/`claim-core`/`margarine`로 분리한 것과 같은 기준(역할 응집도)으로 경계를 잡는다.
- **ADR-2. DB per Service** — 서비스마다 독립 DB로 결합도를 낮추고 장애·배포를 격리.
- **ADR-3. BRMS 대신 전략 패턴 계산기** — 외부 룰 엔진의 종속성·비용·개발문화 영향을 피하고, OCP로 담보 확장에 대응. (카카오페이 보상팀의 실제 판단과 동일)
- **ADR-4. 보장 판단에 RAG + Hermes** — 약관을 코드에 하드코딩하지 않고 RAG로 조회. 판단 근거를 남겨 규제/감사 대응. 모델은 역할별로 분리.

---

## 12. 범위 밖 (의도적으로 뺀 것)

- 실제 OCR(TrOCR)·S3·Lambda 이미지 처리 → 서류는 JSON 텍스트로 단순화
- 실제 계좌이체 → 지급은 상태 변경 + 로그
- 담당자 배당·사고조사·담보 N개·멀티 상품
- 복잡한 인증(간단한 JWT 통과만)

> 이 범위를 잘라내도 **MSA 핵심(모놀리식→분리, Kafka 비동기, DB per service, 장애 격리)** 과 **AI 사용성(서류 추출 + 약관 RAG 판단)** 은 모두 포함된다.
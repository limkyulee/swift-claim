# Swift Claim Architecture

이 문서는 현재 레포의 설계 문서와 로컬 인프라 구현 기준으로 MSA 구조를 그림으로 표현한다.

## 1. MSA System Architecture

```mermaid
flowchart LR
    user[Client / User]

    subgraph app["Application Services"]
        gateway["api-gateway<br/>Spring Cloud Gateway<br/>Circuit Breaker"]
        channel["claim-channel<br/>Claim Intake API<br/>POST /claims"]
        core["claim-core<br/>Adjudication + Calculator<br/>LLM extraction / RAG decision"]
        payment["payment-consumer<br/>Payment processing<br/>Payment log / notification"]
    end

    subgraph kafka["Kafka"]
        receivedTopic[("claim.received")]
        approvedTopic[("claim.approved")]
    end

    subgraph db["DB per Service"]
        channelDb[("channel_db<br/>PostgreSQL")]
        coreDb[("core_db<br/>PostgreSQL")]
        paymentDb[("payment_db<br/>PostgreSQL")]
    end

    subgraph external["External / Stretch"]
        llm["LLM<br/>Document extraction"]
        rag["Terms RAG / Vector Store<br/>Coverage decision"]
        hermes["Hermes Agent<br/>stretch replacement"]
    end

    user -->|"HTTP request"| gateway
    gateway -->|"route"| channel
    channel -->|"save original claim"| channelDb
    channel -->|"publish"| receivedTopic
    receivedTopic -->|"consume"| core
    core -->|"extract structured context"| llm
    core -->|"retrieve terms / decide coverage"| rag
    rag -. "can be replaced by" .-> hermes
    core -->|"save adjudication result"| coreDb
    core -->|"publish when approved"| approvedTopic
    approvedTopic -->|"consume"| payment
    payment -->|"save payment history"| paymentDb
```

## 2. Local Infrastructure Topology

```mermaid
flowchart TB
    host["Local Host"]

    subgraph docker["Docker Compose project: swift-claim"]
        kafkaBroker["swift-claim-kafka<br/>Confluent Kafka 7.6.1<br/>KRaft broker + controller"]
        topicInit["swift-claim-kafka-topic-init<br/>creates claim.received / claim.approved"]
        kafkaUi["swift-claim-kafka-ui<br/>Kafka UI"]

        channelDb["swift-claim-channel-db<br/>PostgreSQL 16<br/>channel_db"]
        coreDb["swift-claim-core-db<br/>PostgreSQL 16<br/>core_db"]
        paymentDb["swift-claim-payment-db<br/>PostgreSQL 16<br/>payment_db"]

        kafkaData[("kafka-data")]
        channelData[("channel-db-data")]
        coreData[("core-db-data")]
        paymentData[("payment-db-data")]
    end

    host -->|"localhost:29092"| kafkaBroker
    host -->|"http://localhost:8085"| kafkaUi
    host -->|"localhost:5433"| channelDb
    host -->|"localhost:5434"| coreDb
    host -->|"localhost:5435"| paymentDb

    topicInit -->|"depends on healthy Kafka"| kafkaBroker
    kafkaUi -->|"kafka:9092"| kafkaBroker

    kafkaBroker --> kafkaData
    channelDb --> channelData
    coreDb --> coreData
    paymentDb --> paymentData
```

## 3. Claim Processing Flow

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Gateway as api-gateway
    participant Channel as claim-channel
    participant ChannelDB as channel_db
    participant Kafka as Kafka
    participant Core as claim-core
    participant CoreDB as core_db
    participant AI as LLM / Terms RAG
    participant Payment as payment-consumer
    participant PaymentDB as payment_db

    User->>Gateway: POST /claims
    Gateway->>Channel: Route claim intake request
    Channel->>ChannelDB: Save claim as RECEIVED
    Channel->>Kafka: Publish claim.received
    Kafka-->>Core: Consume claim.received
    Core->>CoreDB: Save / update as ADJUDICATING
    Core->>AI: Extract document fields and decide coverage

    alt Covered
        Core->>CoreDB: Save APPROVED + payout formula
        Core->>Kafka: Publish claim.approved
        Kafka-->>Payment: Consume claim.approved
        Payment->>PaymentDB: Save payment result as PAID
    else Not covered or excluded
        Core->>CoreDB: Save REJECTED + reason
    end
```

## 4. Service Boundary Summary

| Boundary | Responsibility | Data Ownership | Async Contract |
|---|---|---|---|
| `api-gateway` | 외부 API 진입점, 라우팅, Circuit Breaker | 없음 | 없음 |
| `claim-channel` | 청구 접수, 원본 서류 저장, 접수 이벤트 발행 | `channel_db` | publishes `claim.received` |
| `claim-core` | 서류 추출, 약관 기반 보장 판단, 보험금 계산 | `core_db` | consumes `claim.received`, publishes `claim.approved` |
| `payment-consumer` | 승인 청구 지급 처리, 지급 로그 | `payment_db` | consumes `claim.approved` |
| Kafka | 서비스 간 비동기 이벤트 전달 | `kafka-data` volume | `claim.received`, `claim.approved` |

## 5. Current Implementation Level

- 구현 완료: Docker Compose 기반 Kafka, Kafka UI, 서비스별 PostgreSQL 3개, Kafka topic init.
- 설계 확정: `api-gateway`, `claim-channel`, `claim-core`, `payment-consumer` 모듈 경계.
- 구현 예정: Spring Boot 서비스 코드, API Gateway 라우팅, Kafka producer/consumer, LLM/RAG 통합, Circuit Breaker.

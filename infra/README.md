# Infra

로컬 개발용 인프라 구성입니다. 설계 문서의 MSA 흐름을 바로 붙일 수 있도록 Kafka 토픽 2개와 서비스별 PostgreSQL 데이터베이스 3개를 제공합니다.

## 구성

| 구성 요소 | 컨테이너 | 내부 주소 | 로컬 주소 |
|---|---|---|---|
| Kafka | `swift-claim-kafka` | `kafka:9092` | `localhost:29092` |
| Kafka UI | `swift-claim-kafka-ui` | `kafka-ui:8080` | `http://localhost:8085` |
| claim-channel DB | `swift-claim-channel-db` | `channel-db:5432/channel_db` | `localhost:5433/channel_db` |
| claim-core DB | `swift-claim-core-db` | `core-db:5432/core_db` | `localhost:5434/core_db` |
| payment-consumer DB | `swift-claim-payment-db` | `payment-db:5432/payment_db` | `localhost:5435/payment_db` |

기본 DB 계정은 `swift_claim` / `swift_claim`입니다. 로컬 포트와 계정은 `infra/docker/.env`에서 바꿀 수 있습니다.

## 실행

```bash
cp infra/docker/.env.example infra/docker/.env
docker compose --env-file infra/docker/.env -f infra/docker/docker-compose.yml up -d
```

토픽 초기화는 `kafka-topic-init` 컨테이너가 자동으로 수행합니다.

```bash
docker compose --env-file infra/docker/.env -f infra/docker/docker-compose.yml ps
docker compose --env-file infra/docker/.env -f infra/docker/docker-compose.yml logs kafka-topic-init
```

## Kafka 토픽

| 토픽 | 파티션 | replication factor | 용도 |
|---|---:|---:|---|
| `claim.received` | 3 | 1 | `claim-channel`이 청구 접수 후 발행하고 `claim-core`가 소비 |
| `claim.approved` | 3 | 1 | `claim-core`가 승인된 청구를 발행하고 `payment-consumer`가 소비 |

## 종료

```bash
docker compose --env-file infra/docker/.env -f infra/docker/docker-compose.yml down
```

볼륨까지 지우고 처음부터 다시 시작하려면 다음 명령을 사용합니다.

```bash
docker compose --env-file infra/docker/.env -f infra/docker/docker-compose.yml down -v
```

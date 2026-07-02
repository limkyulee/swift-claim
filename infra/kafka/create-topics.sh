#!/usr/bin/env bash
set -euo pipefail

BOOTSTRAP_SERVER="${KAFKA_BOOTSTRAP_SERVER:-kafka:9092}"
TOPICS=(
  "claim.received:3:1"
  "claim.approved:3:1"
  "payment.failed:3:1"
)

for topic_config in "${TOPICS[@]}"; do
  IFS=":" read -r topic partitions replication_factor <<< "${topic_config}"

  kafka-topics \
    --bootstrap-server "${BOOTSTRAP_SERVER}" \
    --create \
    --if-not-exists \
    --topic "${topic}" \
    --partitions "${partitions}" \
    --replication-factor "${replication_factor}"
done

kafka-topics \
  --bootstrap-server "${BOOTSTRAP_SERVER}" \
  --describe

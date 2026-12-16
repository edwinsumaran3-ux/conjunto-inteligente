#!/usr/bin/env bash
# Restauración probada: RTO/RPO medidos contra snapshot en S3/MinIO
set -euo pipefail
SNAPSHOT=${1:?uso: restore_test.sh s3://bucket/snapshot.dump.gz}
RTO_TARGET=900; RPO_TARGET=3600
START=$(date +%s)
pg_restore --clean --if-exists -d bim_restore < <(aws s3 cp "$SNAPSHOT" - | gunzip)
END=$(date +%s)
RTO=$((END-START))
LAST_WAL=$(aws s3 ls "$SNAPSHOT.wal/" | tail -1 | awk '{print $1, $2}')
RPO=$(( $(date +%s) - $(date -d "$LAST_WAL" +%s) ))
echo "RTO=${RTO}s (objetivo ${RTO_TARGET}s)  RPO=${RPO}s (objetivo ${RPO_TARGET}s)"
[ "$RTO" -lt "$RTO_TARGET" ] && [ "$RPO" -lt "$RPO_TARGET" ] \
  && echo "RESTORE_TEST=PASS" || { echo "RESTORE_TEST=FAIL"; exit 1; }

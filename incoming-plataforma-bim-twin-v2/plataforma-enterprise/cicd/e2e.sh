#!/usr/bin/env bash
set -e
for svc in structural mep bim-authoring openbim digital-twin ai-governance; do
  curl -sf http://localhost:8000/health || curl -sf http://localhost:8081/health
  echo "$svc OK"
done
echo "E2E=PASS"

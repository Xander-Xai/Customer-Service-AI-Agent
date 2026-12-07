#!/usr/bin/env bash
set -u
export TEST_DISTRIBUTED_DB_URL=postgresql://postgres:postgres@127.0.0.1:55433/csai_runtime_test
export TEST_REDIS_URL=redis://127.0.0.1:56379
cd /home/dev/projects/customer-service-final-governance-20261205
python3 scripts/durable_soak.py --workers 1 --tasks 40 --work-seconds 2 --post-tool-seconds 0.5 --timeout 600 \
  --out artifacts/final-governance-20261205/recheck/soak/workers-1.json
python3 scripts/durable_soak.py --workers 2 --tasks 40 --work-seconds 2 --post-tool-seconds 0.5 --timeout 600 \
  --out artifacts/final-governance-20261205/recheck/soak/workers-2.json
python3 scripts/durable_soak.py --workers 4 --tasks 900 --work-seconds 4 --post-tool-seconds 0.5 --kill-after 45 --timeout 1800 \
  --out artifacts/final-governance-20261205/recheck/soak/workers-4-soak.json
echo SOAK_ALL_DONE

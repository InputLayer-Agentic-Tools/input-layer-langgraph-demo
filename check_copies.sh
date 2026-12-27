#!/usr/bin/env bash
# Each demo runs alone, so these files are copied. This checks that the copies are equal.
set -euo pipefail
cd "$(dirname "$0")"
for file in app/inputlayer.py app/webhook.py tests/unit/test_webhook.py; do
  diff "supplier-registration/$file" "renovation-quote/$file"
done
echo "The copies are equal."

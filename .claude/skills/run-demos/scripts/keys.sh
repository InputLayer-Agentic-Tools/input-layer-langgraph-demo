#!/usr/bin/env bash
# Says which keys of a demo are filled, without showing any value.
# Use: keys.sh supplier-registration | renovation-quote
cd "$(dirname "$0")/../../../../${1:?which demo?}" || exit 1
[[ -f .env ]] || cp .env.example .env
echo "$PWD/.env"
model_key=GEMINI_API_KEY
grep -qE "^MODEL=[\"']?anthropic:" .env && model_key=ANTHROPIC_API_KEY
for key in INPUTLAYER_API_KEY "$model_key"; do
  if grep -qE "^$key=[^[:space:]\"']+[[:space:]]*$" .env; then echo "$key: filled"
  elif grep -qE "^$key=.*[^[:space:]]" .env; then echo "$key: remove the spaces or quotes"
  else echo "$key: empty"; fi
done

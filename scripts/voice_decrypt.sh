#!/usr/bin/env bash
# Decrypts the owner's voice reference for this run only (never committed). Key: NF_VOICE_KEY secret.
set -euo pipefail
[ -n "${NF_VOICE_KEY:-}" ] || { echo "NF_VOICE_KEY secret missing: voice reference unavailable"; exit 0; }
for f in assets/voice/*.enc; do
  [ -e "$f" ] || continue
  openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -in "$f" -out "${f%.enc}" -pass env:NF_VOICE_KEY
done
echo "voice reference decrypted"

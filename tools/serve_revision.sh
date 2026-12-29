#!/usr/bin/env bash
# Supply one verified local GGUF. No automatic download and no external endpoint.
set -euo pipefail
model="${1:?Path to the pinned Gemma 4 26B-A4B GGUF required}"
expected=ef728c8e0c337fd1067b947af006e38a9ef2419e56feced4fd29b4bf0636e30c
[[ "$(basename "$model")" == "gemma-4-26B-A4B-it-UD-Q4_K_XL.gguf" ]] || { echo 'Unexpected GGUF filename' >&2; exit 2; }
python3 - "$model" "$expected" <<'PY'
import hashlib, sys
with open(sys.argv[1], 'rb') as f:
    digest = hashlib.file_digest(f, 'sha256').hexdigest()
if digest != sys.argv[2]:
    sys.exit('Wrong model SHA-256')
print('Model SHA-256 verified', digest, flush=True)
PY
llama-server --version 2>&1 | grep -F '10360 (48d22e295)' >/dev/null || { echo 'Expected llama.cpp b10360 (48d22e295)' >&2; exit 2; }
exec llama-server -m "$model" -c 32768 --parallel 1 --host 127.0.0.1 --port 8080 \
  -ngl 99 --jinja --alias gemma-4-26B-A4B

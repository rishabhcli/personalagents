#!/usr/bin/env bash
# Refuse to commit any literal value from .env (and common key prefixes). Hard rule: no keys in the repo.
set -euo pipefail
root="$(git rev-parse --show-toplevel)"
diff="$(git diff --cached -U0 --no-color -a | LC_ALL=C tr -d '\000' | grep -a '^+' | grep -av '^+++' || true)"
[ -z "$diff" ] && exit 0
fail=0
if [ -f "$root/.env" ]; then
  while IFS='=' read -r k v; do
    [[ -z "$k" || "$k" =~ ^# || -z "${v:-}" || ${#v} -lt 12 ]] && continue
    [[ "$k" =~ _URL$ || "$k" == MODEL ]] && continue   # public values, not secrets
    v="${v%\"}"; v="${v#\"}"
    if grep -aqF -- "$v" <<<"$diff"; then echo "❌ staged change contains the value of $k from .env"; fail=1; fi
  done < "$root/.env"
fi
if grep -aqE '(sk-[A-Za-z0-9_-]{20,}|sk-ant-[A-Za-z0-9_-]{20,}|pho_sk_[A-Za-z0-9]{10,}|smk_[A-Za-z0-9]{10,}|tr-[A-Za-z0-9]{20,})' <<<"$diff"; then
  echo "❌ staged change looks like it contains an API key"; fail=1
fi
if git diff --cached --name-only | grep -qE '(^|/)\.env$|PRIVATE|builderbase/credits-|\.ics$'; then echo "❌ .env or a PRIVATE file is staged"; fail=1; fi
[ $fail -eq 0 ] || { echo "Commit blocked. Unstage the secret: git restore --staged <file> (or git rm --cached <file> before the first commit)."; exit 1; }

#!/usr/bin/env bash
# Pre-commit guard (the repo is PUBLIC). Blocks staged changes that contain:
#   - any secret value from .env (URLs and model names are skipped: they are public),
#   - a phone number from .env (*PHONE*/*LINE* keys) written with or without separators,
#   - a participant-only promo code from the gitignored context/builderbase/credits-*.txt files,
#   - anything shaped like an API key, or a .env / PRIVATE / credits / .ics file.
# Works from the main checkout and from git worktrees (gitignored files are read from the main checkout).
set -euo pipefail
root="$(git rev-parse --show-toplevel)"
main_root="$(cd "$(git rev-parse --git-common-dir)/.." && pwd)"
diff="$(git diff --cached -U0 --no-color -a | LC_ALL=C tr -d '\000' | grep -a '^+' | grep -av '^+++' || true)"
[ -z "$diff" ] && exit 0
fail=0

envfile=""
for f in "$root/.env" "$main_root/.env"; do [ -f "$f" ] && { envfile="$f"; break; }; done
if [ -n "$envfile" ]; then
  while IFS='=' read -r k v; do
    [[ -z "$k" || "$k" =~ ^# || -z "${v:-}" ]] && continue
    v="${v%\"}"; v="${v#\"}"
    if [[ "$k" =~ PHONE|LINE ]]; then
      digits="$(tr -dc '0-9' <<<"$v" | tail -c 10)"
      [ ${#digits} -ge 7 ] || continue
      pattern="$(sed -E 's/(.)/\1[^0-9]{0,3}/g' <<<"$digits")"
      if grep -aqE -- "${pattern%\[^0-9\]\{0,3\}}" <<<"$diff"; then echo "❌ staged change contains the phone number in $k"; fail=1; fi
      continue
    fi
    [[ ${#v} -lt 12 || "$k" =~ _URL$ || "$k" =~ MODEL ]] && continue   # short values, URLs and model names are not secrets
    if grep -aqF -- "$v" <<<"$diff"; then echo "❌ staged change contains the value of $k from .env"; fail=1; fi
  done < "$envfile"
else
  echo "⚠️  no .env found: skipping the .env value check"
fi

# Participant-only promo codes: read at commit time from the gitignored credit files, so the codes never live in git.
for f in "$main_root"/context/builderbase/credits-*.txt; do
  [ -f "$f" ] || continue
  for code in $(grep -aoE '(CODE|code) +[A-Z0-9][A-Z0-9-]{4,}' "$f" | awk '{print $2}'); do
    if grep -aqF -- "$code" <<<"$diff"; then echo "❌ staged change contains a participant promo code from $(basename "$f")"; fail=1; fi
  done
done

if grep -aqE '(sk-[A-Za-z0-9_-]{20,}|sk-ant-[A-Za-z0-9_-]{20,}|pho_sk_[A-Za-z0-9]{10,}|smk_[A-Za-z0-9]{10,}|tr-[A-Za-z0-9]{20,})' <<<"$diff"; then
  echo "❌ staged change looks like it contains an API key"; fail=1
fi
if git diff --cached --name-only | grep -qE '(^|/)\.env$|PRIVATE|builderbase/credits-|\.ics$'; then echo "❌ .env, a PRIVATE file, a credits file or an .ics invite is staged"; fail=1; fi
[ $fail -eq 0 ] || { echo "Commit blocked. Unstage the secret: git restore --staged <file> (or git rm --cached <file> before the first commit)."; exit 1; }

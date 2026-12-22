#!/usr/bin/env bash
# Salva sul ramo corrente i file di dati indicati, anche se nel frattempo un altro workflow ha scritto gli stessi file.
# 22/12/2026: prima un conflitto di "git pull --rebase" faceva perdere l'aggiornamento e il job risultava riuscito.
# Uso: commit_data.sh "<messaggio>" <file o cartella>...
# Vince la versione appena prodotta, ma solo per i file indicati. Esce con errore se non riesce a salvare.
set -euo pipefail
msg="$1"; shift
branch="${GITHUB_REF_NAME:-$(git rev-parse --abbrev-ref HEAD)}"
git config user.name "investment-os-data-bridge[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
tmp="$(mktemp -d)"
for p in "$@"; do
  if [ -e "$p" ]; then mkdir -p "$tmp/$(dirname "$p")"; cp -R "$p" "$tmp/$(dirname "$p")/"; else echo "Assente, saltato: $p"; fi
done
for i in 1 2 3 4 5; do
  git fetch -q origin "$branch"
  git reset -q --hard "origin/$branch"
  cp -R "$tmp/." .
  for p in "$@"; do if [ -e "$p" ]; then git add -- "$p"; fi; done
  if git diff --cached --quiet; then echo "Nessuna modifica."; exit 0; fi
  git commit -q -m "$msg"
  if git push -q origin "HEAD:$branch"; then echo "Salvato al tentativo $i: $(git rev-parse --short HEAD)"; exit 0; fi
  sleep $((i * 3))
done
echo "::error::Dati NON salvati dopo 5 tentativi"
exit 1

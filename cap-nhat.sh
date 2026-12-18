#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 build_lich.py
if [ -d .git ]; then
  git add index.html lich.ics lich.json manifest.json build_lich.py cap-nhat.sh
  if ! git diff --cached --quiet; then
    git commit -m "Cap nhat lich $(date '+%Y-%m-%d %H:%M')"
    git push origin main
    echo "Da day len GitHub Pages: https://shime-68kk.github.io/lich-quang/"
  else
    echo "Lich khong doi, khong can push."
  fi
fi

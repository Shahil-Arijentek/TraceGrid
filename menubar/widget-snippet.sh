#!/bin/zsh
# Usage Widget — paste into Shortcuts "Run Shell Script" (shell: zsh)
TOK=$(curl -s --max-time 8 http://127.0.0.1:8787/api/stats | python3 -c 'import json,sys
d=json.load(sys.stdin); t=d.get("summary",{}).get("total_tokens") or 0
print(f"{t/1e6:.1f}M" if t>=1e6 else f"{t/1e3:.1f}K")' 2>/dev/null)
AG=$(curl -s --max-time 5 http://127.0.0.1:8787/api/orchestration | python3 -c 'import json,sys
d=json.load(sys.stdin); n=len(d.get("children",[]))
print(("LIVE" if d.get("live") else "idle") + " · " + str(n))' 2>/dev/null)
[ -z "$TOK" ] && { echo "⚠︎ offline"; exit 0; }
echo "● ${AG:-?} — ${TOK} today"

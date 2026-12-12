#!/bin/sh
# Agent hook: tell SiteGoose Terminal this tab's state. Does nothing outside SiteGoose Terminal.
[ -n "$SITEGOOSE_TAB_ID" ] && [ -n "$SITEGOOSE_TAB_DIR" ] || exit 0
input=$(cat 2>/dev/null)   # hook JSON from stdin
f="$SITEGOOSE_TAB_DIR/$SITEGOOSE_TAB_ID"
if [ "$1" = clear ]; then rm -f "$f" "$f.session"; exit 0; fi
printf '%s' "$1" > "$f.tmp" && mv -f "$f.tmp" "$f"
# remember the Claude session id so the tab can be branched
sid=$(printf '%s' "$input" | grep -o '"session_id" *: *"[A-Za-z0-9-]*"' | head -1 | sed 's/.*"\([A-Za-z0-9-]*\)"$/\1/')
[ -n "$sid" ] && printf '%s' "$sid" > "$f.session"
# remember your last request, for the tab's one-line recap
case "$input" in
  *'"UserPromptSubmit"'*)
    printf '%s' "$input" | python3 -c 'import json,sys
p = " ".join(str(json.load(sys.stdin).get("prompt") or "").split())[:300]
p and open(sys.argv[1] + ".tmp", "w").write(p)' "$f.prompt" 2>/dev/null && mv -f "$f.prompt.tmp" "$f.prompt" 2>/dev/null ;;
esac
exit 0

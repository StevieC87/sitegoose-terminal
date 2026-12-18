#!/bin/sh
# Agent hook: tell SiteGoose Terminal this tab's state. Does nothing outside SiteGoose Terminal.
[ -n "$SITEGOOSE_TAB_ID" ] && [ -n "$SITEGOOSE_TAB_DIR" ] || exit 0
input=$(cat 2>/dev/null)   # hook JSON from stdin
f="$SITEGOOSE_TAB_DIR/$SITEGOOSE_TAB_ID"
if [ "$1" = clear ]; then rm -f "$f" "$f.session" "$f.agent" "$f.error"; exit 0; fi
# an API error ended the turn (StopFailure): keep its kind (rate_limit, server_error…) for the pop-up,
# written before the status so the app finds it when it sees "failed"
if [ "$1" = failed ]; then
  err=$(printf '%s' "$input" | grep -o '"error" *: *"[a-z_]*"' | head -1 | sed 's/.*"\([a-z_]*\)"$/\1/')
  printf '%s' "${err:-unknown}" > "$f.error"
fi
# why it waits (permission_prompt or elicitation_dialog): only a permission prompt gets an Approve button
if [ "$1" = waiting ]; then
  kind=$(printf '%s' "$input" | grep -o '"notification_type" *: *"[a-z_]*"' | head -1 | sed 's/.*"\([a-z_]*\)"$/\1/')
  printf '%s' "${kind:-unknown}" > "$f.wait"
fi
printf '%s' "$1" > "$f.tmp" && mv -f "$f.tmp" "$f"
# remember the Claude session id so the tab can be branched
sid=$(printf '%s' "$input" | grep -o '"session_id" *: *"[A-Za-z0-9-]*"' | head -1 | sed 's/.*"\([A-Za-z0-9-]*\)"$/\1/')
[ -n "$sid" ] && printf '%s' "$sid" > "$f.session" && printf claude > "$f.agent"
# Codex passes its event as an argument: remember its session (for branching) and your last request
if [ -n "$2" ]; then
  python3 -c 'import json,re,sys
e = json.loads(sys.argv[1]); f = sys.argv[2]
sid = str(e.get("thread-id") or e.get("thread_id") or e.get("session_id") or "")
if re.fullmatch(r"[A-Za-z0-9-]{8,64}", sid):
    open(f + ".session", "w").write(sid); open(f + ".agent", "w").write("codex")
msgs = e.get("input-messages") or e.get("input_messages") or []
p = " ".join(str(msgs[-1] if msgs else "").split())[:300]
if p:
    open(f + ".prompt.tmp", "w").write(p)' "$2" "$f" 2>/dev/null && [ -f "$f.prompt.tmp" ] && mv -f "$f.prompt.tmp" "$f.prompt"
fi
# remember your last request, for the tab's one-line recap; not Claude's own wake-ups when a
# background shell or agent finishes, which come in as prompts too
case "$input" in
  *'"UserPromptSubmit"'*)
    printf '%s' "$input" | python3 -c 'import json,re,sys
p = " ".join(str(json.load(sys.stdin).get("prompt") or "").split())[:300]
p and not re.match(r"<(task-notification|agent-message)\b", p) and open(sys.argv[1] + ".tmp", "w").write(p)' "$f.prompt" 2>/dev/null && mv -f "$f.prompt.tmp" "$f.prompt" 2>/dev/null ;;
esac
exit 0

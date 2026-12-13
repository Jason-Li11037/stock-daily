#!/bin/bash
# PreToolUse hook: the broker is read-only. Deny any order-entry MCP tool
# (place_*, review_*, cancel_*, exercise_*, decline_trade_approval), in the main
# session and in subagents. The user places every order personally.
# settings.json only routes order-entry tools here, so this fails closed: if the tool
# name cannot be read (no jq, bad input), the call is blocked too.
input=$(cat)
reason="Broker access is read-only in this ledger: order-entry tools are blocked. The user places every order personally."
if ! command -v jq >/dev/null 2>&1; then
  echo "$reason" >&2
  exit 2
fi
tool=$(printf '%s' "$input" | jq -r '.tool_name // empty' 2>/dev/null)
case "$tool" in
  ""|mcp__*__place_*|mcp__*__review_*|mcp__*__cancel_*|mcp__*__exercise_*|mcp__*__decline_trade_approval)
    jq -n --arg r "$reason" --arg t "${tool:-unknown tool}" '{hookSpecificOutput: {hookEventName: "PreToolUse",
      permissionDecision: "deny", permissionDecisionReason: ($t + ": " + $r)}}'
    ;;
esac
exit 0

#!/bin/bash
# PreToolUse hook: the broker is read-only. Deny any order-entry MCP tool
# (place_*, review_*, cancel_*, exercise_*, decline_trade_approval), in the main
# session and in subagents. The user places every order personally.
input=$(cat)
tool=$(printf '%s' "$input" | jq -r '.tool_name // empty' 2>/dev/null)
case "$tool" in
  mcp__*__place_*|mcp__*__review_*|mcp__*__cancel_*|mcp__*__exercise_*|mcp__*__decline_trade_approval)
    jq -n --arg t "$tool" '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny",
      permissionDecisionReason: ("Broker access is read-only in this ledger: " + $t + " is blocked. The user places every order personally.")}}'
    ;;
esac
exit 0

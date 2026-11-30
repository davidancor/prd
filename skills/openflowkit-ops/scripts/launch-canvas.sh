#!/bin/zsh -l
# Start a Claude Code or Codex session whose OpenFlowKit bridge listens on its own port.
# Usage: launch-canvas.sh <port> [claude|codex] [working directory]
# Example from a new terminal window:
#   open -na Ghostty.app --args -e /path/to/launch-canvas.sh 43120 claude
set -e
PORT="${1:?port, for example 43120}"
HOST="${2:-claude}"
DIR="${3:-$PWD}"
cd "$DIR"
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Port $PORT already has a listener. Pick another port or join it."
  lsof -nP -iTCP:"$PORT" -sTCP:LISTEN
  exit 1
fi
case "$HOST" in
  claude)
    export OPENFLOWKIT_BRIDGE_PORT="$PORT"
    exec claude
    ;;
  codex)
    exec codex -c "mcp_servers.openflowkit.env.OPENFLOWKIT_BRIDGE_PORT=\"$PORT\""
    ;;
  *)
    echo "host must be claude or codex"
    exit 1
    ;;
esac

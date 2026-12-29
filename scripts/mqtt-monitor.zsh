#!/bin/zsh
# Run from a shell on the broker host. No TLS or credentials on the hub side.
set -eu
setopt pipefail
path+=(/opt/homebrew/sbin /opt/homebrew/bin)
umask 077
raw=0
if [[ ${1:-} == --raw ]]; then
  raw=1
  shift
fi
ip=${1:-127.0.0.1}
port=${2:-1883}
if (( $# > 2 )) || [[ $ip != <0-255>.<0-255>.<0-255>.<0-255> || $ip == 0.0.0.0 || $port != <1-65535> ]]; then
  print -u2 'Usage: zsh scripts/mqtt-monitor.zsh [--raw] [local IPv4 address] [port]'
  exit 2
fi
if (( ! raw )) && ! command -v python3 >/dev/null; then
  print -u2 'Install Python 3.9+ for summaries or use --raw to display every message.'
  exit 2
fi

work=$(mktemp -d /tmp/orion-mqtt.XXXXXXXX)
cleanup() {
  if [[ -n ${broker:-} ]]; then
    kill "$broker" 2>/dev/null || true
    wait "$broker" 2>/dev/null || true
  fi
  rm -f "$work"/{broker.conf,send.acl,read.acl,monitor.sock}
  rmdir "$work"
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

# Devices can publish. Only this user's private socket can read messages.
print 'topic write #' > "$work/send.acl"
print 'topic read #' > "$work/read.acl"
cat > "$work/broker.conf" <<EOF
per_listener_settings true
persistence false
listener $port $ip
allow_anonymous true
acl_file $work/send.acl
listener 0 $work/monitor.sock
allow_anonymous true
acl_file $work/read.acl
EOF

mosquitto -c "$work/broker.conf" >&2 &
broker=$!
for attempt in {1..50}; do
  [[ -S "$work/monitor.sock" ]] && break
  kill -0 "$broker" 2>/dev/null || exit 1
  sleep 0.1
done
print -u2 "Listening on $ip:$port. Press Ctrl-C to stop."
if (( raw )); then
  mosquitto_sub --unix "$work/monitor.sock" -t '#' -v
else
  mosquitto_sub --unix "$work/monitor.sock" -t '#' -F '%j' | python3 "${0:A:h}/mqtt_summary.py"
fi

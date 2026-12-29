#!/bin/sh
# Exercise two real XAM export tables without transmitting on the host's LAN.
# Run from the checkout after building the patched SDK's unit_tests target.
set -eu
arch=amd64
if [ "$(uname -m)" = aarch64 ]; then arch=arm64; fi
binary=${1:-port/out/sdk-016-patched/build/out/linux-$arch/unit_tests}
test -x "$binary" || { echo "Expected the patched SDK unit_tests at $binary" >&2; exit 1; }
unset SOTR_SYSTEMLINK_ADDRESS SOTR_SYSTEMLINK_PEER
for mode in broadcast direct; do
echo "Testing System Link $mode discovery"
timeout 25 unshare --user --map-root-user --net sh -eu -s -- "$binary" "$mode" <<'LAN'
ip link set lo up
ip link add client0 type veth peer name host0
ip addr add 192.0.2.1/24 dev client0
unshare --net sh -eu -c '
  ip link set lo up
  until ip link show host0 >/dev/null 2>&1; do sleep 0.05; done
  ip addr add 192.0.2.2/24 dev host0
  ip link set host0 up
  exec "$1" "[.lan-pair]"
' sh "$1" &
peer=$!
trap 'kill "$peer" 2>/dev/null || true' EXIT
# Wait until unshare has moved the child out of our network namespace.
while [ "$(readlink /proc/$$/ns/net)" = "$(readlink /proc/$peer/ns/net)" ]; do
  kill -0 "$peer"
  sleep 0.05
done
ip link set host0 netns "$peer"
ip link set client0 up
if [ "$2" = direct ]; then export SOTR_SYSTEMLINK_PEER=192.0.2.2; fi
"$1" '[.lan-pair]'
wait "$peer"
trap - EXIT
LAN
done

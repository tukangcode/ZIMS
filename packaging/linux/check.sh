set -eu
export XDG_DATA_HOME="$PWD/test data"
for port in 18841 18842; do
    "$1" --no-browser --port "$port" &
    pid=$!
    trap 'kill "$pid" 2>/dev/null || true' EXIT
    base=http://127.0.0.1:$port
    curl -fsS --retry 12 --retry-connrefused --retry-delay 1 "$base/" -o hub.html
    grep -qi 'ZIM Maker Kit' hub.html
    curl -fsS -H 'Content-Type: application/json' -H 'X-ZMK-Requested-With: 1' -d '{}' "$base/api/hub/shutdown"
    wait "$pid"
    trap - EXIT
done

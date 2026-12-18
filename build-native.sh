#!/usr/bin/env bash
# Fast executable build from a local Rattle checkout. No proof verdict is produced.
set -eo pipefail
if [[ $# != 1 ]]; then
    echo "usage: bash build-native.sh /path/to/anthropics/rattle" >&2
    exit 2
fi
project=$(cd "$(dirname "$0")" && pwd)
upstream=$(cd "$1/rattle" && pwd)
cd "$upstream"
if [[ ! -x build/rattle ]]; then
    echo "build/rattle is missing in $upstream. Build the pinned upstream compiler first." >&2
    exit 2
fi
# Use the dependency order from the same checkout as the parser.
source bootstrap/steps.sh
inputs=()
for crate in $(crates compiler/syntax); do
    deps=""
    for dependency in $(dependencies "$crate"); do
        deps="$deps,$(name "$dependency")"
    done
    inputs+=("$(name "$crate")=$upstream/$(root "$crate")$deps")
done
mkdir -p "$project/out"
stage=$(mktemp -d "$project/out/build.XXXXXXXX")
trap 'rm -rf "$stage"' EXIT
build/rattle build --unproved --library-crates core,os,access,heap,global,alloc,std \
    --crate-name contract_scan --output "$stage/contract_scan" \
    "${inputs[@]}" "contract_scan=$project/scan.rt,core,std,syntax"
mv "$stage/contract_scan" "$project/out/contract_scan"

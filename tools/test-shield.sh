#!/bin/bash
# test-shield.sh [cargo test options]: tests the ad blocker's Rust part by itself.
# The folder below stands in for the engine's source, so that a running build isn't disturbed.
set -e
ENGINE=${ENGINE:-/home/user/mozilla-firefox/firefox}
HERE=$(cd "$(dirname "$0")/.." && pwd)
DEV=/home/user/work/shield-dev
mkdir -p $DEV/.cargo
for folder in "$ENGINE"/*/; do ln -sfn "${folder%/}" "$DEV/$(basename "$folder")"; done
ln -sfn "$HERE/tyton" $DEV/tyton
# The engine's own list of crates and their versions, with this one crate as the only member
{ printf '[workspace]\nresolver = "2"\nmembers = ["tyton/shield/rust"]\n\n'
  sed -n '/^\[workspace.package\]/,$p' "$ENGINE/Cargo.toml"; } > $DEV/Cargo.toml
cp "$ENGINE/.cargo/config.toml.in" $DEV/.cargo/config.toml  # made to work as it is
[ -f $DEV/Cargo.lock ] || cp "$ENGINE/Cargo.lock" $DEV/Cargo.lock
cd $DEV
exec nice -n 5 cargo test --offline -p tyton_shield "$@" 2> >(grep -v "^warning: patch\|was not used in the crate graph" >&2)

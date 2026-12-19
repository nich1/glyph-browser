#!/usr/bin/env bash
# Installs the Rust toolchain a Windows build uses and makes it rustup's
# default: the version in build/rust-version.win64 (GLYPH_RUST overrides it),
# with the x86_64-pc-windows-msvc standard library. Every workflow that
# builds or configures with build/mozconfig.win64 runs it after bootstrap:
# build-windows.yml, preflight.yml (windows-cross) and updater-proof.yml.
#
#   scripts/ci/rust-toolchain.sh             install, then print rustc -vV
#   scripts/ci/rust-toolchain.sh check-llvm  after configure (which fetches
#                                            clang): fail when
#                                            rustc's LLVM is newer than the
#                                            bootstrapped clang's
#
# Why the version matters: build/mozconfig.win64 sets GLYPH_CROSS_LTO=1, so
# build/mozconfig optimises
# Rust and C++ together (cross-language LTO and PGO). The bootstrapped clang
# then reads the bitcode and profile data rustc's LLVM wrote, which an older
# LLVM cannot always do: with rustup's stable rustc (LLVM 23) and clang 22 the
# libxul link failed with "Not an int attribute" (run 47724731318).
#
# The version is the one Mozilla builds this Firefox's Windows release with:
# win64-shippable/opt fetches linux64-rust-cross
# (taskcluster/kinds/build/windows.yml:615-618), which is 1.95.0
# (taskcluster/kinds/toolchain/rust.yml:133-157), also MINIMUM_RUST_VERSION
# (python/mozboot/mozboot/util.py:18), at 162.0.1. Its LLVM (22) matches the
# bootstrapped clang (linux64-clang, clang 22:
# taskcluster/kinds/toolchain/clang.yml:174-188). Check it with each new
# Firefox version in `version`.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
GLYPH_RUST="${GLYPH_RUST:-$(tr -d '[:space:]' < "$root/build/rust-version.win64")}"
[[ "$GLYPH_RUST" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "rust-toolchain.sh: bad Rust version '$GLYPH_RUST'" >&2; exit 1; }
target=x86_64-pc-windows-msvc

llvm_major() { sed -nE 's/.*LLVM version:? ([0-9]+)\..*/\1/p; s/.*clang version ([0-9]+)\..*/\1/p' | head -1; }

case "${1:-install}" in
  install)
    rustup toolchain install "$GLYPH_RUST" --profile minimal --target "$target" --no-self-update
    rustup default "$GLYPH_RUST"
    rustc -vV
    ;;
  check-llvm)
    clang="$HOME/.mozbuild/clang/bin/clang"
    rust_llvm="$(rustc -vV | llvm_major)"
    clang_llvm="$("$clang" --version | llvm_major)"
    echo "rustc $(rustc --version | cut -d' ' -f2): LLVM $rust_llvm; bootstrapped clang: LLVM $clang_llvm"
    if [ -z "$rust_llvm" ] || [ -z "$clang_llvm" ] || [ "$rust_llvm" -gt "$clang_llvm" ]; then
      echo "rust-toolchain.sh: rustc's LLVM must not be newer than clang's for cross-language LTO and PGO" >&2
      exit 1
    fi
    ;;
  *)
    echo "usage: $0 [install|check-llvm]" >&2
    exit 2
    ;;
esac

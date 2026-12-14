#!/usr/bin/env bash
# Installs the Rust toolchain a Windows build uses and makes it rustup's
# default: version GLYPH_RUST (set in .github/workflows/build-windows.yml),
# with the x86_64-pc-windows-msvc standard library.
#
#   scripts/ci/rust-toolchain.sh             install, then print rustc -vV
#   scripts/ci/rust-toolchain.sh check-llvm  after configure: fail when
#                                            rustc's LLVM is newer than the
#                                            bootstrapped clang's
#
# Why the version matters: with GLYPH_CROSS_LTO=1, build/mozconfig optimises
# Rust and C++ together (cross-language LTO and PGO). The bootstrapped clang
# then reads the bitcode and profile data rustc's LLVM wrote, which an older
# LLVM cannot always do: with rustup's stable rustc (LLVM 23) and clang 22 the
# libxul link failed with "Not an int attribute" (run 47724731318).
set -euo pipefail

: "${GLYPH_RUST:?GLYPH_RUST must name a Rust version, like 1.95.0}"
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

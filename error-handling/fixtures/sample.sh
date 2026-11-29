#!/bin/bash
# Fixture for the error-handling audit's shell pass. No `set -e`, on purpose.

install_config() {
    # unjustified: a failed copy goes missing and the script carries on
    cp "$1" "$2" 2>/dev/null || true
}

cleanup_temp() {
    # justified: the temp file may already be gone, and a leftover is harmless
    rm -f "$1" 2>/dev/null || true # best-effort cleanup, never fatal
}

count_errors() {
    grep -c ERROR "$1" | sort -n
}

list_dir() {
    ls $1
}

install_config "$1" "$2"
cleanup_temp "$3"

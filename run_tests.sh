#!/usr/bin/env bash
set -uo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON_BIN="${PYTHON:-}"
if [[ -z "$PYTHON_BIN" ]]; then
    if command -v python >/dev/null 2>&1; then
        PYTHON_BIN=python
    elif command -v python.exe >/dev/null 2>&1; then
        PYTHON_BIN=python.exe
    else
        PYTHON_BIN=python3
    fi
fi

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    printf 'Python interpreter not found: %s\n' "$PYTHON_BIN" >&2
    exit 127
fi

ADMIN1_DIR="$SCRIPT_DIR/admin1"
ADMIN2_DIR="$SCRIPT_DIR/admin2"
AUTH_DIR="$SCRIPT_DIR"
if [[ "$PYTHON_BIN" == *.exe ]] && command -v wslpath >/dev/null 2>&1; then
    TEST_ROOT="$(wslpath -w "$SCRIPT_DIR")"
    ADMIN1_DIR="$TEST_ROOT\\admin1"
    ADMIN2_DIR="$TEST_ROOT\\admin2"
    AUTH_DIR="$TEST_ROOT"
fi

total_run=0
total_skipped=0
total_failures=0
total_errors=0
total_expected_failures=0
total_unexpected_successes=0
runner_failed=0

run_suite() {
    local name="$1"
    local start_dir="$2"
    local pattern="$3"
    local output status summary result_line run_count skipped failures errors
    local expected_failures unexpected_successes

    printf '\n== %s ==\n' "$name"
    output="$("$PYTHON_BIN" -m unittest discover -s "$start_dir" -p "$pattern" 2>&1)"
    status=$?
    output="${output//$'\r'/}"
    printf '%s\n' "$output"

    summary="$(printf '%s\n' "$output" | grep -E '^Ran [0-9]+ tests? in ' | tail -n 1 || true)"
    result_line="$(printf '%s\n' "$output" | grep -E '^(OK|FAILED)( \(|$)' | tail -n 1 || true)"
    if [[ -z "$summary" || -z "$result_line" ]]; then
        printf 'Could not read unittest summary for %s.\n' "$name" >&2
        runner_failed=1
        return
    fi

    run_count="$(printf '%s\n' "$summary" | sed -E 's/^Ran ([0-9]+) tests? in .*/\1/')"
    skipped=0
    failures=0
    errors=0
    expected_failures=0
    unexpected_successes=0
    if [[ "$result_line" =~ skipped=([0-9]+) ]]; then
        skipped="${BASH_REMATCH[1]}"
    fi
    if [[ "$result_line" =~ failures=([0-9]+) ]]; then
        failures="${BASH_REMATCH[1]}"
    fi
    if [[ "$result_line" =~ errors=([0-9]+) ]]; then
        errors="${BASH_REMATCH[1]}"
    fi
    if [[ "$result_line" =~ expected\ failures=([0-9]+) ]]; then
        expected_failures="${BASH_REMATCH[1]}"
    fi
    if [[ "$result_line" =~ unexpected\ successes=([0-9]+) ]]; then
        unexpected_successes="${BASH_REMATCH[1]}"
    fi

    total_run=$((total_run + run_count))
    total_skipped=$((total_skipped + skipped))
    total_failures=$((total_failures + failures))
    total_errors=$((total_errors + errors))
    total_expected_failures=$((total_expected_failures + expected_failures))
    total_unexpected_successes=$((total_unexpected_successes + unexpected_successes))
    if [[ "$status" -ne 0 ]]; then
        runner_failed=1
    fi
}

run_suite "Admin 1" "$ADMIN1_DIR" "test_*.py"
run_suite "Admin 2" "$ADMIN2_DIR" "test_*.py"
run_suite "Authentication" "$AUTH_DIR" "test_authentication.py"

total_passed=$((total_run - total_skipped - total_failures - total_errors - total_expected_failures - total_unexpected_successes))
printf '\nCombined result: %s passed, %s skipped, %s failed, %s errors\n' \
    "$total_passed" "$total_skipped" "$total_failures" "$total_errors"

if [[ "$runner_failed" -ne 0 ]]; then
    exit 1
fi

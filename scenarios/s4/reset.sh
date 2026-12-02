#!/bin/bash
# S4 reset: known-good wide IP and every backend member healthy.
. "$(dirname "$0")/../lib.sh"
"$(dirname "$0")/fix.sh"
chaos_reset

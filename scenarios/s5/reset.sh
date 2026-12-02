#!/bin/bash
# S5 reset: known-good TTL and every backend member healthy.
. "$(dirname "$0")/../lib.sh"
"$(dirname "$0")/fix.sh"
chaos_reset

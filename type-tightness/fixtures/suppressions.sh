#!/bin/bash
# shellcheck disable=SC2034
unused=1
# shellcheck disable=SC2154  # set by the caller
echo "$caller"
# why: the glob is intentional
# shellcheck disable=SC2086
echo $flags

#!/usr/bin/env bash
# Build grampssearch addon zip for GRAMPS distribution.
set -e

VERSION=$(python3 -c "
import re, sys
with open('grampssearch.gpr.py') as f:
    m = re.search(r'version=\"([^\"]+)\"', f.read())
print(m.group(1) if m else sys.exit(1))
")

ZIPNAME="grampssearch-${VERSION}.zip"

# Remove old zip if present.
rm -f "$ZIPNAME"

# Zip up the plugin under a `grampssearch/` top-level directory so
# the archive unpacks directly into the GRAMPS plugins folder.
WORKDIR=$(mktemp -d)
trap 'rm -rf "$WORKDIR"' EXIT
mkdir -p "$WORKDIR/grampssearch"
cp -r __init__.py grampssearch.gpr.py *.py api tests README.md ARCHITECTURE.md CONTRIBUTING.md "$WORKDIR/grampssearch/"

# Strip cache + OS junk before zipping.
find "$WORKDIR" -type d -name __pycache__ -exec rm -rf {} +
find "$WORKDIR" -type f -name ".DS_Store" -delete

( cd "$WORKDIR" && zip -r "$OLDPWD/$ZIPNAME" grampssearch )

echo "Built: $ZIPNAME"

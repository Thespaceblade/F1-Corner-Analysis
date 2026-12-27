#!/usr/bin/env bash
# Download the predictions layer (small JSON files) and the time Azure stored each file.
# live_predictions.py reads those times from _stored.json to tell which predictions
# were in place before qualifying started.
#
#   scripts/etl/pull-predictions.sh [dest]     default data/predictions
set -euo pipefail

ACCOUNT="${AZURE_STORAGE_ACCOUNT:?set AZURE_STORAGE_ACCOUNT to the storage account name}"
CONTAINER="${AZURE_STORAGE_CONTAINER:-f1-data}"
DEST="${1:-data/predictions}"

"$(dirname "$0")/pull-layer.sh" predictions "$DEST"
az storage blob list --account-name "$ACCOUNT" --auth-mode login --container-name "$CONTAINER" \
  --prefix predictions/ --num-results '*' --query '[].[name, properties.creationTime]' \
  --only-show-errors -o json |
  python3 -c 'import json, sys; print(json.dumps({n.removeprefix("predictions/"): t for n, t in json.load(sys.stdin)}))' \
  > "$DEST/_stored.json"

#!/usr/bin/env bash
# Upload one layer of the dataset to Azure Blob storage.
#
#   scripts/etl/push-layer.sh silver                upload all of data/silver
#   scripts/etl/push-layer.sh silver changed.txt    upload only the paths listed (one per line,
#                                                   relative to data/silver), as written by
#                                                   session_parquet.py build --changed-list
#   scripts/etl/push-layer.sh bronze changed.txt    the same for bronze.py stage --changed-list
#
# Manifest files always go last, so readers never see one point at a missing file.
# Bronze goes to the Cool access tier: it is written once and rarely read.
set -euo pipefail

ACCOUNT="${AZURE_STORAGE_ACCOUNT:?set AZURE_STORAGE_ACCOUNT to the storage account name}"
CONTAINER="${AZURE_STORAGE_CONTAINER:-f1-data}"
LAYER="${1:?usage: push-layer.sh bronze|silver|gold [changed-list]}"
case "$LAYER" in bronze|silver|gold) ;; *) echo "unknown layer $LAYER" >&2; exit 2 ;; esac
SRC="${LAYER_DIR:-data/$LAYER}"
LIST="${2:-}"
TIER=Hot
[ "$LAYER" = bronze ] && TIER=Cool

[ -d "$SRC" ] || { echo "$SRC does not exist" >&2; exit 1; }

upload() {
  az storage blob upload --account-name "$ACCOUNT" --auth-mode login \
    --container-name "$CONTAINER" --name "$LAYER/$1" --file "$SRC/$1" \
    --tier "$TIER" --overwrite --only-show-errors -o none
}

files="$(mktemp)"
trap 'rm -f "$files"' EXIT
if [ -z "$LIST" ]; then
  # Whole layer: batch-upload the data files, then send the manifests one by one below.
  for pattern in '*.parquet' '*.json.gz'; do
    az storage blob upload-batch --account-name "$ACCOUNT" --auth-mode login \
      --destination "$CONTAINER" --destination-path "$LAYER" --source "$SRC" \
      --pattern "$pattern" --tier "$TIER" --overwrite --only-show-errors -o none
  done
  (cd "$SRC" && find . -type f -name '*manifest.json' | sed 's|^\./||' | sort) > "$files"
  echo "Uploaded $(find "$SRC" -type f \( -name '*.parquet' -o -name '*.json.gz' \) | wc -l | tr -d ' ') data files to $CONTAINER/$LAYER"
else
  grep -v '^$' "$LIST" > "$files" || true
fi

count=0
# Data files first, then manifests.
for pass in data manifest; do
  while IFS= read -r rel; do
    case "$rel" in *..*|/*) echo "skipping unsafe path $rel" >&2; continue ;; esac
    case "$rel" in *manifest.json) is_manifest=manifest ;; *) is_manifest=data ;; esac
    [ "$is_manifest" = "$pass" ] || continue
    upload "$rel"
    count=$((count + 1))
  done < "$files"
done
echo "Uploaded $count files to $CONTAINER/$LAYER"

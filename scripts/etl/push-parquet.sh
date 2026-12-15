#!/usr/bin/env bash
# Upload Parquet files to Azure Blob storage.
#   scripts/etl/push-parquet.sh                 upload the whole data/parquet folder
#   scripts/etl/push-parquet.sh changed.txt     upload only the paths listed (one per
#                                               line, relative to data/parquet), as
#                                               written by session_parquet.py build --changed-list
# manifest.json always goes last, so readers never see it point at missing files.
set -euo pipefail

ACCOUNT="${AZURE_STORAGE_ACCOUNT:?set AZURE_STORAGE_ACCOUNT to the storage account name}"
CONTAINER="${AZURE_STORAGE_CONTAINER:-f1-data}"
SRC="${PARQUET_DIR:-data/parquet}"
LIST="${1:-}"

upload() {
  az storage blob upload --account-name "$ACCOUNT" --auth-mode login \
    --container-name "$CONTAINER" --name "parquet/$1" --file "$SRC/$1" \
    --overwrite --only-show-errors -o none
}

if [ -z "$LIST" ]; then
  az storage blob upload-batch --account-name "$ACCOUNT" --auth-mode login \
    --destination "$CONTAINER" --destination-path parquet --source "$SRC" \
    --pattern '*.parquet' --overwrite --only-show-errors -o none
  upload manifest.json
  echo "Uploaded $(find "$SRC" -name '*.parquet' | wc -l | tr -d ' ') Parquet files and manifest.json"
  exit 0
fi

count=0
while IFS= read -r rel; do
  [ -z "$rel" ] || [ "$rel" = manifest.json ] && continue
  case "$rel" in *..*|/*) echo "skipping unsafe path $rel" >&2; continue ;; esac
  upload "$rel"
  count=$((count + 1))
done < "$LIST"
if grep -qx manifest.json "$LIST"; then upload manifest.json; fi
echo "Uploaded $count changed Parquet files"

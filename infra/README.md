# Azure hosting

The site runs on **Azure Container Apps** (Azure for Students subscription, North Central US).
Session data is a Parquet dataset in Azure Blob storage (see `scripts/etl/README.md`). The app
reads it with DuckDB through its managed identity and caches the files it uses on local disk.

The site was called F1 Corner Analysis until December 2026. Azure resources cannot be renamed, so they
keep the old name.

| Resource | Name |
|---|---|
| Resource group | `rg-f1-corner-analysis` |
| Container App (scale to zero, 0.5 vCPU / 1 GiB) | `f1-corner-analysis` |
| Container Apps environment | `cae-f1-corner-analysis` |
| Container registry (Basic) | `f1corneranalysis17975` |
| Storage account (Standard LRS, Hot, Entra ID auth only) / container | `f1cornerdata17975` / `f1-data` |
| Log Analytics (30 days, 0.1 GB/day cap) | `log-f1-corner-analysis` |
| Azure OpenAI (chatbot) | `aoai-f1-corner-analysis` |
| GitHub deploy identity (federated, `main` only; Contributor on the RG, AcrPush) | `id-github-deploy` |

Public address: https://telapex.jasonindata.com. The earlier address, https://f1.jasonindata.com, still works.
Each is a custom domain on the Container App with a free Azure managed certificate; DNS is at Namecheap
(a CNAME to the Azure URL below and an `asuid.` TXT record).

Azure URL: https://f1-corner-analysis.proudmoss-478c2e70.northcentralus.azurecontainerapps.io

The app scales to zero when idle, so the first request after a quiet period is a cold start.

## Chatbot model (Azure OpenAI)

Resource `aoai-f1-corner-analysis`, deployment `gpt-4.1-mini` (GlobalStandard, 100K tokens/min; the
subscription allows 200K).
Azure retires this model on April 14, 2027. As of December 2026 the subscription has 0 quota for every
newer chat model, so a replacement needs a quota request first.
No API key: the Container App's managed identity has "Cognitive Services OpenAI User" on the resource.
The app reads `AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_DEPLOYMENT`.

gpt-4.1-nano would be cheaper, but this subscription has 0 quota for it. To switch later, request
quota, add a `gpt-4.1-nano` deployment, and update `AZURE_OPENAI_DEPLOYMENT`.

## Data storage

`infra/provision-storage.sh` creates the storage account, gives the Container App
`Storage Blob Data Reader` and `id-github-deploy` `Storage Blob Data Contributor` on the
container, uploads silver and gold (see the Architecture section of the main README), sets `DATA_SOURCE=parquet` and `PARQUET_BLOB_URL` on the
Container App, and sets the repo variable `AZURE_STORAGE_ACCOUNT` that the ingest workflow uses.
Shared keys and anonymous access are off.

## Manual deploy

```bash
az acr login -n f1corneranalysis17975
docker build --platform linux/amd64 -t f1corneranalysis17975.azurecr.io/f1-corner-analysis:manual .
docker push f1corneranalysis17975.azurecr.io/f1-corner-analysis:manual
az containerapp update -g rg-f1-corner-analysis -n f1-corner-analysis --image f1corneranalysis17975.azurecr.io/f1-corner-analysis:manual
```

## Automatic deploys (GitHub Actions)

`.github/workflows/deploy-azure.yml` builds, pushes and rolls out on every push to `main`.
It stays skipped unless these exist in the GitHub repo settings (all set on 2026-12-14, using `id-github-deploy`):

- Secrets `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID` for an identity with a
  federated credential for `repo:Thespaceblade@63805624/Telapex@1080582720:ref:refs/heads/main`
  (GitHub added the owner and repo ids to this subject when the repo was renamed), holding
  `Contributor` on the resource group and `AcrPush` on the registry.
- Variable `AZURE_DEPLOY_ENABLED` = `true`.

## Monitoring

`.github/workflows/monitor.yml` runs twice a day, and after every ingest and deploy. It checks that:

- the home page loads and a session request returns data from Blob storage,
- the last race is on the site within 4 days (compared with Jolpica's calendar),
- the chatbot names the winner of the latest race and looked it up in the site's data,
- the last qualifying was predicted before it started, and scored within 2 days,
- the ingest workflow is on, its last run passed, and it passed within the last 9 days,
- `main` has had a commit within the last 45 days.

A problem opens one issue labelled `monitoring`, assigned to the repo owner, so GitHub sends an
email. The issue closes itself when everything passes. To check right now, run the workflow by hand
from the Actions tab, or run `GITHUB_REPOSITORY=Thespaceblade/Telapex python
scripts/monitoring/check_health.py --dry-run` locally.

Each run wakes the app for a few minutes. Two runs a day use about 6% of the Container Apps free
monthly grant (180,000 vCPU-seconds). Each run also asks the chatbot one short question.

GitHub turns off scheduled workflows in public repos after 60 days without repository activity,
this one and the ingest included. The 45 day check opens the issue about two weeks before that:
merge any PR into `main` and the 60 days start again. If they were turned off anyway, turn them back
on from the Actions tab. The monitor does not keep itself alive through the API, because GitHub does
not document that this works and has taken down the best known action that did it.

In January the ingest already asks for the new season. Until its schedule is published the run
finishes with nothing to fetch.

## Recreate from scratch

`SUBSCRIPTION=<id> ./infra/provision.sh`

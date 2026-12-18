# INFO49971 Cloud Economics Term Project

Open the [project documentation](docs/Project%20Documentation.docx) for the
Floci setup, pricing assumptions and worked calculations. All amounts are in USD.

## Start and stop

Start Docker Desktop. In the folder containing `compose.yaml`, run these commands.

```powershell
docker compose up -d --build
docker compose ps
```

When both services are healthy, open [Floci FinOps Explorer](http://localhost:8501).
Docker installs Python and the dependencies. To stop the services and keep
the saved data, run `docker compose stop`. The PowerShell shortcuts are
`.\start.ps1` and `.\stop.ps1`.

## Local services

| Service | Address |
| --- | --- |
| Streamlit dashboard | http://localhost:8501 |
| Assignment Floci emulator | http://localhost:4567 |

Compose runs Floci 2.3.0-compat. Keep the dashboard endpoint at
`http://floci:4566` inside Docker. The host uses port 4567. Compose sets
the signing region to `us-east-1` and both local test credentials to `test`.

## Run the simulated demo

1. In **Settings**, select **Test Pricing API connection**.
2. On a fresh Floci instance, open **Cost allocation**, select **Simulated demo**
   and choose **Create missing samples in Floci** if shown.
3. In **Budgets & alerts**, choose **Simulated demo** and **Nov 2026**.
   Check the $5,000 monthly limit and 80% warning, then select **Save budgets**
   to initialize the local budgets.
4. In **Cost Explorer**, keep **Simulated demo** and all filters selected.
   Use September 1 through November 30, 2026 and **Export filtered detail**
   to save the full billing sample. The app generates these records in memory.
5. In **Optimization recommendations**, choose the changes to model. In
   the same session, open **Executive overview** and select **Download report CSV**.

The demo uses simulated spending and utilization. The separate **Modeled usage.csv**
option reads `finops-app/data/usage.csv`, a six-day October sample. It uses the
region, configuration, usage unit, quantity and rate on each row. For a monthly
projection the original overview multiplies average daily cost by 30.4375.

## Pricing Explorer (Module 1)

**Pricing catalog** loads On-Demand prices automatically from the local Floci
Pricing API. Choose a service, then a region and configuration. The region
list comes from the products Floci returns. The bundled catalog only has
`us-east-1`. Select **All** to compare the available EC2 instance types.
Expand **Pricing details** to inspect the raw products and service attributes.

Save one price or all displayed prices. Saving the same SKU and price dimension
again updates its entry in `finops-app/data/pricing_catalog.csv`. **Export CSV**
downloads the saved catalog with the original units and numeric USD rates.
For example, the dashboard shows Lambda's $0.0000002 per request as $0.20 per
million requests. The Builder & Estimator fetches its own current Floci prices.

For EC2, compare one Linux instance in the selected region with a simulated
one-year Reserved commitment. Local Floci returned only On-Demand terms.
On-Demand cost uses the selected monthly hours times the hourly rate.
Reserved cost assumes 730 paid hours per month at an editable discount
(30% by default), with no upfront payment. Annual savings use 12 identical
months before rounding. Negative savings mean On-Demand costs less.
This comparison is separate from November's optimization plan.

## Cost Explorer (Module 2)

Choose a source on **Cost Explorer**. Filters, monthly and daily charts, the
highest-cost service, the grouped breakdown and the CSV all use that source.
The month comparison includes only the selected dates. Percent change uses
the first selected month as the baseline. With a zero baseline, only the
dollar change is meaningful.

- **Simulated demo** generates daily records in memory for September–November
  2026. Monthly spending rises from $4,000 to $4,500 to $5,200. November is
  $200 over the assignment's $5,000 budget. The optimizer and departmental
  budgets use the same demo. Export filtered detail to save the dataset.
- **Floci Cost Explorer API** uses Boto3 GetCostAndUsage with daily unblended
  USD cost and usage quantity by service and region. The dashboard includes
  both selected dates. Empty or unavailable API responses are labelled and
  never silently replaced by simulated records.
- **Modeled usage.csv** uses the original Usage & tagging data, including any
  edits made there. Its initial October 1–6 total is $7.03.

The demo uses assumed prices of $0.096 per EC2 m5.large instance-hour,
$0.023 per S3 Standard GB-month and $0.0000002 per Lambda request in both
regions. Each month's cost is the sum of its service quantities multiplied by
their respective rates.

| Simulated month | EC2 instance-hours | S3 GB-months | Lambda requests | Cost (USD) |
| --- | ---: | ---: | ---: | ---: |
| September 2026 | 30,000 | 40,000 | 1,000,000,000 | $4,000 |
| October 2026 | 34,000 | 44,000 | 1,120,000,000 | $4,500 |
| November 2026 | 40,000 | 48,000 | 1,280,000,000 | $5,200 |

E-commerce in us-east-1 accounts for 60% of modeled usage. In
us-west-2, Analytics owns compute and requests, and IT Operations owns the
S3 backups. Together they account for 40%. Weekend compute and request traffic
are lower. The second region is simulated. See `finops-app/app/billing.py`
for the monthly quantities and daily distribution.

Local checks on Floci 2.3.0-compat found GetCostAndUsage (daily, monthly and
grouped by service or region), GetDimensionValues and GetTags responded.
GetCostForecast returned UnknownOperationException. The September–November
query returned 91 daily periods with zero spend, so the demo is the default.

## Builder & Estimator (Modules 3 and 4)

Select **Builder & Estimator** and check any combination of EC2, S3 and Lambda.
Choose one region for the scenario. The page reads On-Demand sample prices in
USD from the local Floci Pricing API. These are estimates, not AWS invoices.

| Resource | Monthly calculation | Example in us-east-1 |
| --- | --- | ---: |
| EC2 Linux, shared tenancy | Instances × hours each × hourly price | 3 m5.large × 100 × $0.096 = $28.80 |
| One S3 Standard bucket | Average GB stored × price per GB-month | 500 × $0.023 = $11.50 |
| One Lambda function | Invocations × price per request | 2,000,000 × $0.0000002 = $0.40 |

This example costs **$40.70 per month** and **$488.40 per year**. The annual
estimate uses 12 identical months before rounding. Daily and hourly averages
divide the annual estimate by 365 and 8,760. EC2 while running is the hourly
price multiplied by instance count, regardless of the monthly schedule.

EC2 accepts 0–744 hours per instance per month (default 730). Floci's sample
S3 price covers up to 51,200 GB-months. The app withholds the total if a rate
is missing, ambiguous, unsupported or outside its tier. Exclusions include
EC2 disks, S3 operations, Lambda duration and memory, transfers, taxes, free
tiers and discounts.

Use **Save scenario** with a unique name and **Load scenario** to restore
inputs and refresh prices. The local file `finops-app/data/ec2_scenarios.json`
supports older EC2-only saves. Scenarios do not change usage or budgets.

## Workload Simulator (Module 6)

Choose an EC2 type and move the monthly requests slider. The default assumes
one instance can serve 2.5 million requests per month. This is an editable
classroom assumption, independent of the selected instance type. Floci supplies
the hourly price. It does not measure the application's capacity.

Divide monthly requests by capacity and round up to a whole instance. Each
instance runs for 730 hours per month. Zero requests assumes zero instances.
At $0.096 per hour for m5.large, 5 million requests need two instances and
cost $140.16 per month. The chart shows each increase in fleet cost, and
the table compares 1, 5 and 15 million requests with the same settings.

This estimate covers Linux On-Demand EC2 compute in `us-east-1` only. It assumes even demand
and omits peak traffic, redundancy, storage and transfer charges. Validate
capacity with load testing before making real sizing decisions. The simulator
does not provision resources or change saved scenarios.

**Fixed vs. auto scaling** uses the same monthly volume and hourly rate
with uneven traffic. Half the requests arrive in 25% of the hours (twice
average demand). The rest arrive in 75% of the hours (two-thirds of average).
Round each fleet up, with a minimum of two instances for nonzero traffic
and zero when shut down. The fixed fleet runs at peak capacity for 730 hours.
Auto scaling runs at peak for 182.5 hours and off-peak for 547.5 hours.
Both assume the same existing load balancer and exclude its cost. This
simulation assumes instant scaling. Verify startup delays, health checks
and peak response times before relying on the projected savings.
At 5 million monthly requests, four fixed m5.large instances cost $280.32.
Running four at peak and two off-peak costs $175.20. This comparison and
the Reserved example are separate from the five November savings estimates.

## Optimization recommendations (Module 7)

Open **Optimization recommendations** with **Simulated demo** selected.
Check or uncheck changes to see the projected cost, monthly savings and
comparison by service. Expand **Resource comparison and performance checks**
to review usage and risks. Export the current selection as CSV. The separate
**Modeled usage.csv** option retains the starter's illustrative suggestions.

The baseline comes from November 2026 in Cost Explorer. The following
utilization assumptions are simulated for that month. Each rule applies
to a different resource, using the demo's original rate.

| Proposed change | Monthly usage change | Estimated savings |
| --- | --- | ---: |
| Pause idle Analytics EC2 workers | 40 workers × 100 fewer hours | $384.00 |
| Right-size E-commerce EC2 | 60 to 51 workers at 400 hours each | $345.60 |
| Remove duplicate E-commerce S3 objects | 3,600 fewer GB-months | $82.80 |
| Expire old IT Operations backups | 3,200 fewer GB-months | $73.60 |
| Prevent duplicate E-commerce Lambda invocations | 120 million fewer requests | $24.00 |

The EC2 sizing rule assumes evenly shared demand. Divide the larger of 59%
peak CPU and 52% peak memory by the 70% utilization ceiling, multiply by
60 workers and round up. Keep at least two workers. This projects 51 workers.
Validate under peak load and failover before making operational changes.
The peak utilization chart assumes the same work is evenly redistributed.
At 51 instances the projected peaks are 59% × 60 / 51 = 69.4% CPU and
52% × 60 / 51 = 61.2% memory. These are estimates from simulated inputs.
The S3 comparison uses 28,800 GB-months of E-commerce files in us-east-1
and 19,200 GB-months of backups in us-west-2, both at $0.023 per GB-month.
Toggle the cleanup choices independently to see each cost change.
Storage savings assume a full month after cleanup. The model excludes
one-time implementation costs.

With all five changes, projected spending falls from $5,200 to $4,290.
The $910 reduction is 17.5% of original spending. The demo checks the
$5,000 budget separately from the $780 savings target. These are estimates.
The controls do not modify infrastructure, budgets, or billing records.
Check worker restart times and peak latency, test failover, verify duplicate
files and restore a retained backup before cleanup. Preserve retries for
failed Lambda requests.

## Executive overview (Module 8)

**Simulated demo** opens the November 2026 management report. **Download
report CSV** exports the totals, September–November trend, breakdowns and
recommendations. Annual spending assumes twelve months at November's rate.
Departments follow the simulated billing records used in Budgets & alerts.
The report uses the saved budget and the changes selected in Optimization
recommendations for this session. **Modeled usage.csv** opens the original
date-filtered overview.

## Budgets & alerts (Module 9)

Choose **Simulated demo** and a billing month. The default $5,000 monthly
budget covers E-commerce ($2,700), Analytics ($1,700) and IT Operations ($600).
November spending totals $5,200. Department limits and the overall cap can
be edited separately. The optimizer uses the same saved overall cap.

Set recurring limits and an alert threshold under **Edit monthly budgets**.
Choose **Save budgets** to persist the settings in `data/demo_budgets.json`
and create or update four monthly USD cost budgets in local Floci. On a new
emulator, save once to initialize them. Only the project's `INFO49971-Demo-`
budgets are synced. Department budgets use the Department tag filter.
The app verifies saved amounts through DescribeBudget. If Floci is offline,
local limits still work. Save again after reconnecting to sync.

The app calculates utilization as spending divided by the limit. Under the
warning threshold is normal. The warning begins at 80% by default, 100%
means reached, and above 100% means exceeded. These are dashboard alerts.
Floci returned no actual spending, so the app uses the simulated Cost Explorer
records. **Modeled usage.csv** keeps the original starter budgets separate.

## Cost allocation and resource tags (Module 11)

Choose **Cost allocation** and **Simulated demo**. On a fresh local Floci
instance, click **Create missing samples in Floci**. This creates two EC2
instances, three S3 buckets and two Lambda functions with the prefix
`info49971-demo-`. It preserves existing samples and edits. No Lambda function
is invoked. All resource operations use the local emulator.

One sample represents each of the six region/service groups from Cost Explorer.
The extra sandbox bucket has zero cost and no tags. The ingest Lambda starts
without a CostCenter. Its $102.40 November spend belongs to Analytics and is
unallocated when grouping by CostCenter. The tag checks distinguish a missing
resource from a resource with missing tags.

Choose a month and group by Department, Project, Environment, Owner, CostCenter,
Service or Region. The current Floci tags apply to the selected month's
simulated spending. Editing tags changes the allocation view, leaving the
original billing records and departmental budgets unchanged.

Under **View or edit resource tags**, select a resource, complete all five
fields and save. For example, set the ingest function's CostCenter to CC1002.
The app reads back the tags before confirming the change. **Export allocation
report** downloads the selected month's resource costs, group, share, tags and
missing fields. Choose **Modeled usage.csv** for the original starter report.

## Checks

```powershell
docker compose ps
docker compose logs --tail 50 dashboard
docker compose exec -T dashboard python scripts/smoke_test.py
docker compose exec -T dashboard python scripts/test_pricing_explorer.py
docker compose exec -T dashboard python scripts/test_cost_explorer.py
docker compose exec -T dashboard python scripts/test_ec2_builder.py
docker compose exec -T dashboard python scripts/test_workload_simulator.py
docker compose exec -T dashboard python scripts/test_optimizer.py
docker compose exec -T dashboard python scripts/test_management_report.py
docker compose exec -T dashboard python scripts/test_budgets.py
docker compose exec -T dashboard python scripts/test_cost_allocation.py
```

The [assignment brief](https://slate.sheridancollege.ca/d2l/le/content/1533031/viewContent/19897525/View)
and [original starter sources](downloads/SOURCES.md) are available for reference.

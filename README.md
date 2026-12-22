# kenya-fuel-tracker

Kenya's maximum pump prices for every town, and the consumer price index, collected automatically every month and published as a dashboard. Python and GitHub Actions, with no dependencies beyond the standard library.

**[See the dashboard](https://leonard-ccna.github.io/kenya-fuel-tracker/)**: what petrol, diesel and kerosene cost in Nairobi now and since November 2024, how that compares with prices in general, and the price in each of more than 200 towns.

![Nairobi's current prices for super petrol, diesel and kerosene with their changes on last month and on a year ago, above a step chart of each fuel's price since November 2024](docs/images/dashboard.png)

## Where the numbers come from

| Data | Source | How it's read |
|---|---|---|
| Maximum pump prices, every town, every pricing period | [EPRA's pump-price page](https://www.epra.go.ke/pump-prices) (the Energy and Petroleum Regulatory Authority) | One HTML table of about 6,000 rows, parsed with the standard library's `HTMLParser` |
| Consumer price index and inflation, monthly since 2014 | The Kenya National Bureau of Statistics' CPI, through the [IMF's data API](https://data.imf.org/) | SDMX 2.1 XML, parsed with `xml.etree` |

EPRA sets prices on the 14th of each month for the 30 days from the 15th. Its page only keeps about two years, so **this repository is the archive**: every price it has ever read is in [`data/pump_prices.csv`](data/pump_prices.csv), and nothing is deleted when EPRA's page drops old periods.

The Central Bank of Kenya's inflation page sits behind a bot check, and KNBS's own site couldn't be read from GitHub's servers (its certificate didn't verify), so consumer prices come from the IMF, which republishes the same KNBS figures. The IMF lags by a few months, and its breakdown by category (food, transport, housing) lags further. The dashboard says how far each series runs.

## How it updates

[`.github/workflows/update.yml`](.github/workflows/update.yml) runs every day, but only visits a source when something is due: EPRA from the 15th until the new price list appears, the IMF on the 1st, and both on Mondays to catch corrections. Most days it makes no requests at all. Each visit:

1. **Fetches** the source. It reads EPRA's `robots.txt` first, identifies itself honestly in its User-Agent, and makes one request per page. If a server turns it away, it waits a minute, then five, and tries again. It never disguises itself to get through. EPRA's firewall turns away some of GitHub's servers and not others, so a refused day is simply tried again the next.
2. **Merges** what it read with what's already in `data/`: new rows are added, and changed ones are kept as corrections.
3. **Checks** the result before writing anything: prices between KES 50 and 500, Nairobi and at least 20 towns in every period, no implausible jumps in Nairobi, consumer prices with no missing months. If a check fails, that source's data isn't saved.
4. **Logs** what changed in [`data/updates.md`](data/updates.md), rebuilds the dashboard in `docs/`, and commits, but only when something changed.

A run is marked as failed only when it matters: when data fails its checks, or when a source can't be read and its data is overdue (EPRA's list three days after the 15th, or consumer prices more than five months behind). One refused visit doesn't raise an alarm.

### Revisions and late reviews

Pricing periods don't always run from the 15th to the 14th. In April 2026 EPRA announced prices for 15 April to 14 May, then reissued them the next day, and the following period only started on 19 May. The data keeps both April lists. When the dashboard draws prices, each period lasts until the next one starts, so every price shows for the days it was actually in force. A period cut short is marked as replaced, and one that ran long is marked as a late review.

![Nairobi pump prices and the consumer price index, each indexed to 100 in November 2024: the price index rises steadily while fuel jumps in April and May 2026](docs/images/fuel-vs-cpi.png)

## Run it

```bash
pip install -e .
python -m fueltracker update   # fetch what's due, check, merge, log and rebuild the dashboard
python -m fueltracker update --force   # fetch every source now
python -m fueltracker check    # run the checks on data/ without fetching
python -m fueltracker build    # rebuild docs/ from data/
```

The data is plain CSV:

- **`data/pump_prices.csv`**: `start, end, town, petrol, diesel, kerosene`, in KES a litre, one row per town per period.
- **`data/cpi.csv`**: `month, cpi_index, inflation, food_inflation, housing_inflation, transport_inflation`. The index has February 2019 as 100, and inflation is the % change on the same month a year before.
- **[`latest.json`](https://leonard-ccna.github.io/kenya-fuel-tracker/data/latest.json)**, served from the site: the current list as JSON, with every town's change on the list before. Any web page or app can fetch it.
- **`data/sources.json`**: when each source was last read and what it returned.

## How it's built

```
src/fueltracker/
  sources.py    fetching (robots.txt, polite retries) and parsing EPRA's table and the IMF's SDMX
  store.py      the CSV files, merging, the checks, effective periods and the update log
  analysis.py   prices in force on a day, monthly series, indexing, the biggest moves
  charts.py     SVG line charts drawn in Python, with a hover crosshair
  site.py       the dashboard: one static page, plus the CSV files to download
  cli.py        update, check and build
```

- **No dependencies.** Fetching, HTML and XML parsing, CSV and the charts all use the standard library, so the update can't break because a package changed.
- **The dashboard is static.** The charts are SVG drawn at build time and the page loads nothing from elsewhere. The only script adds hover values, the town finder and the sortable table, and every chart has a table with the same numbers.
- **A changed page is refused, not misread.** If EPRA renames a column or the table disappears, parsing stops with a message rather than saving wrong numbers.

## Tests

`pytest` runs 22 tests on saved copies of each source's format, with no network:

- reading EPRA's table and the IMF's XML, and refusing a page whose columns, dates or prices have changed
- polite fetching: waiting and retrying after a 403, giving up after three tries, not retrying a 404, an honest User-Agent, and obeying `robots.txt`
- merging: new rows added, old rows kept when the page drops them, corrections and CPI revisions recorded
- the checks: prices out of range, implausible jumps, a period without Nairobi, too few towns, gaps in consumer prices
- revisions and late reviews: the periods in force when a list is replaced the next day and when a review comes late
- when a source is due and when it's overdue, no requests when nothing is due, and an alarm only once data is overdue
- a whole update with one source failing, data that fails its checks never saved, and a page that escapes what it reads

CI runs them on Python 3.11, 3.12 and 3.13, runs the checks on the data in the repository, and checks the published page matches the data.

## What I practised

- **Data engineering**: a scheduled pipeline that fetches, validates, merges and publishes, keeps its own history and logs every change.
- **Web scraping done properly**: `robots.txt`, an honest User-Agent, one request per page, backing off when refused, and no attempt to get past bot checks.
- **Data quality**: checks that stop bad data at the door, and handling real-world mess like overlapping and late pricing periods.
- **Data visualisation**: a step chart for prices that change on set dates, indexing to compare fuel with prices in general on one axis, and accessible tables under every chart.
- **Economics**: how Kenya sets fuel prices and how consumer price inflation is measured.

## Known limits

- Pump prices start in November 2024, the oldest period on EPRA's page when collection began. Earlier prices are only in EPRA's PDF press releases.
- Prices are the maximum a station may charge; many charge a little less.
- Consumer price figures come from the IMF a few months after KNBS publishes them.

## Licence

MIT for the code. The data belongs to EPRA, KNBS and the IMF. Not affiliated with any of them.

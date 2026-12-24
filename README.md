# EquiVal

**Damodaran's valuation method, executable and auditable.** Value a listed company from its ticker, or a private one from its accounts and business plan. EquiVal builds the discounted cash flow valuation, says where every number came from, flags the data it does not trust, and checks the story against the price, the peers and a leveraged buyout. Then it hands you a live Excel model, or lets an AI agent drive the whole thing through MCP.

Live at **[equival.onrender.com](https://equival.onrender.com)** (the free plan sleeps: the first load can take half a minute). Two links to start with:

- **[A private company in one click](https://equival.onrender.com/?example=1)**: a fictional machinery maker with a business plan and a seller's asking price.
- **[A listed company](https://equival.onrender.com/?t=SWP.PA)**: Sword Group, a French IT services firm, with every assumption sourced.

**[Download an example model](https://github.com/SwannC-F/EquiVal/blob/main/examples/EquiVal_BVI.PA.xlsx)** (Bureau Veritas, December 2026): the DCF and a leveraged buyout in Excel, every cell a formula. Change an input and the value per share, the debt schedule and the IRR follow. **[A filled company sheet](https://github.com/SwannC-F/EquiVal/blob/main/examples/company_sheet_example.xlsx)** shows what to give it for a private company.

<!-- mcp-name: io.github.SwannC-F/equival -->

Personal project, started in September 2025 during my first year at EPITA and rebuilt in December 2026. Open source under the [MIT licence](https://github.com/SwannC-F/EquiVal/blob/main/LICENSE).

![EquiVal in four screens: the home page with its two doors, a private company valued against its asking price, Sword Group, and Airbus](https://raw.githubusercontent.com/SwannC-F/EquiVal/main/docs/demo.gif)

## What it does

**A Damodaran-style DCF.** Free cash flow to the firm over ten years, then stable growth. Given his inputs, the engine gives his value per share exactly, for the example in his spreadsheet and for five valuations he published in 2024 (Apple, Amazon, Meta, Intel, Nike):

- **Growth** comes from analyst consensus or the company's own history. It holds for five years, then fades in a straight line to the stable rate.
- **Margins** move from today's level to a target.
- **R&D is an investment**, as Damodaran treats it: it pays off over years, like a plant. This year's R&D is added back to operating income, less the amortization of past years' R&D, and what is not yet amortized joins invested capital, over his amortizable life for the industry (3 years for software, 5 for semiconductors, 10 for pharmaceuticals). The industry margin it is compared with is his R&D-adjusted one. US companies only, whose annual reports go back far enough; a switch leaves R&D as an expense.
- **Reinvestment** is tied to growth through a sales-to-capital ratio. Growth the company has to pay for is not free: it lowers the cash flow the model discounts. As in Damodaran's spreadsheet, a year's reinvestment pays for the next year's growth, so the capital is in place before the revenue it earns.
- **Taxes** move from the effective rate to the marginal rate. Losses carried forward are used up before any tax is paid.
- **Stable growth** sets the return on new capital explicitly, so the terminal value never assumes growth without reinvestment. Growth after year 10 equals the risk-free rate. The return on new capital fades to the industry's level, not to zero: by default it is the lower of the company's own average over the reported years and its industry's (Damodaran's return on capital by industry, for the home region, or the world when the region has fewer than 20 firms), and never below the cost of capital. Damodaran's spreadsheet defaults to the cost of capital, but his published valuations raise it for firms he sees as lasting (15 % for Apple, Amazon and Meta, 20 % for Nike in 2024; the default only for Intel); a rule cannot judge case by case, and capping at the industry comes closest. This one assumption weighs heavily: on 150 US companies, his default instead lowers the median value by about a fifth of the price.
- **Risk of failure** is set as Damodaran does for a company losing money today: the chance it fails within ten years comes from its bond rating, read off the interest coverage (his failure-rate table: 11.8 % for BB, 50.4 % for CCC and below), and the proceeds are half its book capital, as he ties them for a distressed firm. A loss-maker without debt has no rating to read, so its chance of failure is left at zero for the user to set. Losses carried forward, which spare the company tax until they are used, come from the tax note of the last 10-K.

**A bottom-up cost of capital.**

- The beta is the industry's unlevered beta, relevered at the company's own debt.
- The cost of debt comes from a synthetic rating read off the interest coverage ratio. A company with an operating loss gets BB rather than the table's D, as Damodaran advises for a going concern.
- The risk-free rate is the US 10-year Treasury yield for dollar figures and the ECB's AAA 10-year yield for euro figures.
- The equity and country risk premiums come from Damodaran's January 2026 data.
- A company still building scale keeps moving towards its industry's margin instead of having today's held forever: when its margin is below the industry average (Damodaran's data), it grows faster than its industry and its margin has already risen by two points or more over the record (a convention), the target margin is the industry average, as Damodaran anchors young firms' margins on their industry. A thin margin that has not moved is kept: for Costco it is the business model. A loss-making company converges to the industry average as before. On 151 large US companies this touches 12, mostly software (ServiceNow, Datadog, MongoDB, Shopify), and moves the median software gap to the price from −54 % to −41 %.
- Margins in cyclical industries (oil and gas, steel, chemicals, autos, airlines, semiconductors and others, a listed convention) are normalised over the cycle: the target is the company's own average operating margin over its last ten annual reports (SEC), on today's lease and R&D basis, Damodaran's margin normalized over a cycle, so a peak or a trough is not held forever. A company with fewer than five years on record, or a loss on average, takes its industry's median over ten years of Damodaran's yearly data (2016-2025), as he uses sector averages for short histories. Moving today's margin by the industry's point in the cycle, as EquiVal did before, pushed small chip makers at their own trough lower while Nvidia lifted the industry to a peak; Nvidia's target is now 42 %, close to the 40 % Damodaran used. The bear and bull margins use the industry's lower and upper quartiles.
- Sales-to-capital is the company's own average when its reported years are steady (highest within 1.5 times lowest), else today's ratio, else the industry's. It leaves goodwill out of invested capital, a choice of ours rather than Damodaran's default. Goodwill is the premium paid over the assets when buying another company. Damodaran keeps it in capital, which is right for a company that grows by buying others: its growth pays those premiums again. But the growth EquiVal forecasts comes from analysts, who forecast organic growth, and growing with one's own plants and teams does not buy the old premiums again. Counting them made a serial acquirer pay for its growth twice: FIS needed 2.8 dollars of capital for each extra dollar of revenue with goodwill, 0.9 without, and its value came out below zero. A switch in the assumptions puts goodwill back in, Damodaran's convention, for a company whose growth will come from acquisitions. One-off goodwill and intangible write-downs filed with the SEC are added back to operating income, as Damodaran values the business before one-time charges, but only when the margin this gives is one the company reached in its last four annual reports: a write-down filed outside operating income would otherwise inflate it. Leases are counted once. The lease liability is part of debt; for US GAAP filers, whose operating income still carries the whole rent, the interest part (lease liability × pre-tax cost of debt) is added back to operating income, as Damodaran does. IFRS 16 filers already report it below operating income. The switch is an assumption you can turn off, and the Excel model applies it with a formula.

**Every assumption is sourced.** Each input is tagged with where it came from: *reported* (filings), *market* (quotes, consensus), *derived* (computed from those), *Damodaran* (a dated published dataset), *convention* (a modelling rule with no data behind it) or *you*. The tag and a one-line note follow the number into the web app, the API and the Excel export.

**Questions an investor asks of a valuation:**

- *Is the story credible?* The last four reported years sit next to the forecast, in the same terms: growth, margin, tax rate, sales-to-capital and return on capital, with the gap to each of your assumptions. When the analysts' growth for next year, read from Yahoo Finance, outruns both its industry's and what nine industries in ten are expected to grow (Damodaran's expected growth by industry), a quiet note says whose forecast it is (Nvidia: +80 % from 56 analysts, against 11.7 % for semiconductors).
- *What does the price already assume?* A reverse DCF solves for the growth, margin, sales-to-capital or cost of capital that lands exactly on the market price.
- *What moves the value?* A tornado chart and a two-way sensitivity grid on any pair of drivers.
- *Is the forecast ahead of the accounts?* Analyst consensus is the default growth, taken from the estimates' revenue levels so it runs from the same base as the forecast, the last twelve months (Yahoo's growth percentages run from the last fiscal year, and applying them to a later base counts part of the growth twice). Beyond next year, the company's figure converges halfway to the revenue growth analysts expect for its whole industry over five years, from Damodaran's tables for its region; the industry figure is bounded by the region's 10th and 90th percentiles, since a few small firms can pull an industry average far out (US construction supplies: 61 %). On 108 large companies this brings the median gap to the price from −10 % to −3 % without widening the spread. A business plan entered for a private company is kept as it is. It is checked against the last reported year: more than 3 points ahead (a convention) and the app says so, and the bear story never grows faster than the company last did. A forecast more than 10 points below the last reported year (a convention) is flagged as a likely change of scope, a disposal or a spin-off the accounts do not show yet.
- *Can the data be trusted?* The figures the value of equity rests on are checked before they are used: debt missing from the data while interest is paid, lease liabilities reported as the only debt, interest more than three times what the reported debt should cost, minority interests above a tenth of the market value (still deducted at book value), and a company Yahoo gives no industry or country for. Each threshold is a stated convention, and each check says what to enter instead. Stock exchanges and financial firms Yahoo does not classify are treated as financials.
- *How good or bad could it get?* Three stories, also exported to an Excel sheet: bear and bull edges for growth, margin and sales-to-capital taken from the data (the analysts' lowest and highest revenue estimates, the company's worst and best reported years), each sourced and editable, with the value each story gives. A 10,000-draw simulation then samples each driver between its two edges; its spread is the spread of the evidence, not a width chosen by the model.
- *What do similar companies trade at?* Peer multiples (EV/Revenue, EV/EBITDA, EV/EBIT, P/E), taken as interquartile ranges and applied to this company's own figures. Suggested peers come from Yahoo's "similar companies" and the industry's largest names; only those in the same industry or sector and within ten times the size are kept, each with the reason, and the ones left out are listed with theirs. Damodaran's aggregate multiples for the industry, in the company's home region (US, Europe or global), sit underneath as a reference that does not depend on the peers you pick.
- *What would a buyout return?* An LBO on the same operating story, run quarter by quarter: sources and uses, senior and subordinated debt with a mandatory repayment and a cash sweep, and a revolving credit facility, undrawn at close, that covers any quarter where cash would run short and is repaid first from later cash. Returns come as IRR and multiple of money, with an IRR grid by entry and exit multiple and the equity gain split into EBITDA growth, multiple change and debt paydown. Two maintenance covenants are tested every quarter: net debt over annualised EBITDA under a ceiling (by default the opening leverage plus 30 % headroom, a convention) and debt service coverage, cash available for debt service over interest plus scheduled repayment, at or above 1.0x. Breaches are flagged in the app and in red in Excel. The same buyout is then run on the valuation's bear and bull stories, same price and debt, to show how much of the return depends on the operating case.

**A live Excel model.** The export is a real model, not a dump of values. Every cell on the DCF, cost-of-capital, valuation, LBO and debt schedule sheets is a formula that points back to the inputs: change the beta in Excel and the value per share moves; change the leverage and the quarterly debt schedule, the revolver, the covenant tests and the IRR grid follow. It is laid out the way a bank's model is: a cover sheet with the key outputs, the contents and a colour legend; no gridlines, one font; blue inputs, black formulas, green links to another sheet; negatives in brackets and zeros as a dash; forecast years labelled 2027E against the last twelve months reported; ratios in grey italics under the line they describe; totals ruled, the value per share and the IRR double-ruled; detail rows that fold away; checks (the equity bridge, sources equal uses, no negative debt) summed up on the cover; and a page set-up that prints landscape, one page wide. Each input shows its source, and its note when you point at it. The LBO sheet fits on one screen: assumptions, sources and uses, returns, the three stories and the IRR grid side by side, with the quarter-by-quarter schedule on its own sheet. Grids are shaded green and red, against the share price or a 20 % hurdle. Amounts are shown in millions, thousands or units (chosen at export, millions by default for large companies); the cells keep the full values, so no formula loses precision. The test suite recalculates the exported workbook with an independent engine and checks that it lands on the same value per share, the same buyout IRR and the same covenant breaches as the Python code.

## Run it

```bash
git clone https://github.com/SwannC-F/EquiVal
cd EquiVal
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
(cd web && npm ci && npm run build)
equival serve            # http://localhost:8000
```

From the command line:

```bash
equival value MC.PA                                  # the case, assumption by assumption
equival value AAPL --set growth_years_2_5=0.06       # with your own story
equival export NVDA -o nvda.xlsx                     # the live Excel model
equival export BVI.PA --lbo senior_multiple=5 --lbo exit_multiple=12   # with your own buyout
equival export AAPL --scale thousands                # amounts shown in thousands
```

A private company has no ticker. On the site, choose *Value a private company* and type its figures, or download the Excel template (`GET /api/template`), fill it in and import it back; only that template is read, never an arbitrary workbook. Through the API, post a company sheet instead of a ticker. Amounts are in units of the statements' currency; the industry is one of Damodaran's groups, as `GET /api/reference` lists them.

```bash
curl -X POST localhost:8000/api/value -H 'content-type: application/json' -d '{
  "company": {
    "name": "Example SAS", "country": "France", "industry": "Computer Services", "currency": "EUR",
    "as_of": "2025-12-31", "revenue": 50e6, "operating_income": 6e6, "depreciation": 1.5e6, "capex": 1.8e6,
    "interest_expense": 0.4e6, "debt": 10e6, "cash": 4e6, "leases": 3e6, "book_equity": 20e6,
    "history": [{"year": "2023", "revenue": 44e6}, {"year": "2024", "revenue": 47e6}],
    "asking_enterprise_value": 60e6
  }
}'
```

Beyond the last accounts, the sheet takes what a deal team always has: the management's business plan (growth and the target margin then come from it), one-off items to reverse out of operating income, other debts (unfunded pensions, earn-outs, shareholder loans), tax losses carried forward, and trade receivables, inventory and payables for the working capital. A filled example is in [`examples/company_sheet_example.xlsx`](https://github.com/SwannC-F/EquiVal/blob/main/examples/company_sheet_example.xlsx).

Every endpoint that takes a ticker takes a `company` instead. With no market value to weigh, the cost of capital uses the industry's average debt / equity (Damodaran's practice for private firms); growth comes from the revenue record, since there is no consensus; values are for the whole equity rather than per share. The asking price is optional: given, it plays the part of the market price, so the reverse DCF answers "what does this price assume?" and the buyout enters at it; without it, the buyout enters at the DCF value. Company sheets are never kept or listed.

With Docker, `docker build -t equival . && docker run -p 8000:8000 equival` runs the same image Render deploys (`render.yaml`: New → Blueprint on render.com, pick the repository).

During front-end work, run `uvicorn equival.api.main:app --reload` and `npm run dev` in `web/`; Vite proxies `/api` to port 8000.

No API key is needed locally: market data comes from Yahoo Finance and the ECB, and the Damodaran figures are bundled.

For a US company, the accounts come from its own filings: the XBRL facts of its 10-K and 10-Q, read from the SEC through [edgartools](https://github.com/dgunning/edgartools). Every figure then names its filing (form, date, tag, accession number), and Yahoo is kept for the market (price, shares, beta), the analysts' estimates and any line the filing does not give. The SEC asks every client to say who it is: set `EDGAR_IDENTITY` to a name and an email (`EDGAR_IDENTITY="Jane Doe jane@example.com"`). Without it, EquiVal does not call the SEC and the accounts come from Yahoo, as for companies listed elsewhere.

XBRL tags are standard, but companies do not all use the same ones, so the reading follows rules learnt on real filings: revenue is the largest revenue tag still filed (Costco reports membership fees apart, and stopped using `Revenues` in 2026); every flow must cover the same twelve months as revenue (Accenture still has a depreciation tag last filed in 2020); D&A is depreciation plus amortisation of intangibles when no combined tag exists (Broadcom); debt is added up several ways, keeping the most complete (Accenture files it with its finance leases, Oracle as notes and loans), then the lease liabilities. The four reported years shown beside the forecast come from the annual reports with the same rules, each naming its 10-K; a figure a later report restates is taken from the later report, and Yahoo fills any line a report does not give. On the 45 companies they match Yahoo's history within 10 % for 180 of 184 years of revenue and for every year of tax and equity; debt differs more, as the filings' debt includes the lease liabilities. The more recent accounts win: when Yahoo's run at least half a quarter past the last twelve months the SEC's data can add up, EquiVal uses Yahoo's and says so (Camtek reports its quarters on 6-Ks, and its SEC figures stopped in 2021). When neither source has accounts a punctual filer would have published, the app raises a high alert. When the filing and Yahoo differ by more than 10 % on revenue or operating income over the same twelve months (the band used to compare them on 45 US companies), the app says so. On those 45 companies the median gap to the price barely moves (−11 % with Yahoo's accounts, −10 % with the filings'): the point is knowing where each figure comes from, not a different answer.

Yahoo refuses most requests that come from cloud servers. A deployment therefore reads the same Yahoo data through [API Dojo on RapidAPI](https://rapidapi.com/apidojo/api/yahoo-finance1): set `EQUIVAL_DATA_SOURCE=rapidapi` and `RAPIDAPI_KEY`. The free plan allows 500 requests a month; a new company costs two or three, and its peer suggestions about six more. Peer suggestions there come from Yahoo's similar companies only, not the industry's largest names.

Answers are kept so they are not asked twice: statements for a week, prices and consensus for six hours. Render's free plan wipes memory and disk when the service sleeps, so a deployment keeps them in [Upstash Redis](https://upstash.com) (set `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN`). Locally, `EQUIVAL_CACHE_DIR` keeps them in a folder instead.

## Use it from an AI agent (MCP)

EquiVal is also an [MCP](https://modelcontextprotocol.io) server, so an agent such as Claude can drive it. The split is the point: the agent reads the annual report and argues the story, the engine does the arithmetic and says where every number came from. The agent is told never to compute a value itself.

It runs on your own machine, over stdio. With [uv](https://docs.astral.sh/uv/), nothing to install first:

```bash
claude mcp add equival -- uvx equival mcp
```

Straight from GitHub, for the latest unreleased code: `claude mcp add equival -- uvx --from git+https://github.com/SwannC-F/EquiVal equival mcp`.

For Claude Desktop, add it to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "equival": {
      "command": "uvx",
      "args": ["equival", "mcp"]
    }
  }
}
```

From a clone, `pip install -e .` gives the same `equival mcp` command. The server is listed in the official [MCP Registry](https://registry.modelcontextprotocol.io) as `io.github.SwannC-F/equival`.

| Tool | What it does |
|---|---|
| `value_listed_company` | Values a ticker: equity value against the market, every assumption with its source, the data checks |
| `value_private_company` | Values a company from its figures, the same company sheet the site takes |
| `what_the_price_assumes` | Reverse DCF on the market price, or on a seller's asking price |
| `run_buyout` | The LBO on the same story: debt, revolver, covenants, IRR on three stories |
| `compare_with_peers` | Peer multiples and Damodaran's industry benchmark |
| `export_excel` | Writes the live Excel model to the Downloads folder |
| `list_industries_and_countries` | The groups and countries the reference data covers |

A typical run: the agent values E.ON, reads the note that Yahoo reports no debt although the company pays 2.45 bn EUR of interest, finds the debt in the annual report, runs the case again with it in `overrides` and says where the figure came from. Tickers are read from Yahoo Finance on your machine, so no key is needed; set `EDGAR_IDENTITY` in the server's environment for US accounts to come from the SEC filings.

## How it is built

```
equival/
  core/          pure functions, no I/O
    dcf.py         the FCFF engine, vectorised so Monte Carlo runs in one pass
    wacc.py        bottom-up beta, synthetic rating, cost of capital
    analysis.py    reverse DCF, sensitivity, tornado, simulation
    lbo.py         buyout model
    comps.py       trading comparables
    history.py     the track record, in the forecast's own terms
    provenance.py  a value and where it came from
  data/
    yahoo.py       statements, quotes, consensus (yfinance), ECB euro yield
    rapidapi.py    the same Yahoo data through API Dojo, for servers Yahoo refuses
    sec.py         US accounts from the SEC filings (edgartools), with the rules that read them
    store.py       answers kept across restarts: Upstash Redis, a folder, or memory
    industries.py  Yahoo industry → Damodaran industry group
    damodaran.json dated snapshot of Damodaran's datasets
  build.py       turns a company snapshot into a case: the default rule for every assumption
  report/excel.py  the live Excel model
  api/main.py    FastAPI, also serves the built web app
  cli.py
web/             React + TypeScript (Vite), charts drawn in SVG by hand
DESIGN.md        the visual system: dark panel for inputs, bright stage for the result
scripts/refresh_damodaran.py   rebuilds damodaran.json each January
tests/           hand-computed cases, offline fixtures, Excel recalculation
```

The engine never fetches anything and the data layer never decides an assumption. `build.py` is the one place where defaults are chosen, and each rule is written next to its value.

## Tests

```bash
pytest -m "not network"   # offline: engine, defaults, Excel recalculation, LBO, comps
pytest -m network         # one end-to-end run on live data
ruff check . && mypy      # mypy runs in strict mode
```

The engine tests use cases worked out by hand: a no-growth company is a perpetuity, stable growth at a return equal to the cost of capital adds no value, losses carried forward delay tax, and so on.

## Limits

- **Financial firms.** Free cash flow to the firm means little for a bank. EquiVal says so when it detects one, but it does not ship an equity model yet.
- **Leases and R&D.** The US GAAP lease adjustment uses the domicile as a stand-in for the accounting standard (Yahoo gives none), and it applies only when Yahoo reports a lease liability. R&D is not capitalised.
- **Data gaps.** Outside the US, losses carried forward are not read; enter them from the annual report. Employees' unvested shares and options are counted for US companies through the filing's diluted share count, which Damodaran's method splits into unvested shares counted and options valued; a loss-making company files no dilution, so only its options are counted, and its unvested shares are missed. Outside the US, the accounts are Yahoo's. For US companies, the four-year track record comes from the annual reports too, with Yahoo's figure for any line a report does not give.
- **Risk-free rate outside USD and EUR.** It falls back to the US Treasury yield, flagged as a proxy for you to override.
- **Suggested peers.** Yahoo's similar companies follow what its readers look at next, not a business classification; the filters keep the list plausible, not right. Edit it. Peer multiples are Yahoo's own figures, not lease-adjusted.

## Next

- **European accounts from the filings.** US accounts come from the SEC; European ones still come from Yahoo. Listed companies in the EU file their annual reports in ESEF, but no free source serves them well today: on the CAC 40 and DAX companies of the calibration, filings.xbrl.org has none of the German ones and only part of the French, some a year late, and ESEF covers annual reports only, with no quarters. The EU's single access point for company filings (ESAP) is planned from 2027; EquiVal will read European accounts from it then, with the same rules and the same provenance as for the SEC.

## Credits

Method and reference data: Aswath Damodaran (NYU Stern), whose datasets are public at [pages.stern.nyu.edu/~adamodar](https://pages.stern.nyu.edu/~adamodar/). The first version's infrastructure branch (`architecture`) is by [Tanguy Ducrocq](https://github.com/tanguydcq).

SEC filings: read with [edgartools](https://github.com/dgunning/edgartools) by Dwight Gunning (MIT licence), which fetches the XBRL facts, respects the SEC's rate limit and computes the trailing twelve months.

## Licence

[MIT](https://github.com/SwannC-F/EquiVal/blob/main/LICENSE). The bundled reference data (`equival/data/damodaran.json`) is compiled from Aswath Damodaran's public datasets; credit him when you use it.

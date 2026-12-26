# Task: research one listed company

Find the figures below with web search, then call `submit_company` once.

**Where to look, in order:** annual report or results press release on the company's own site, stock exchange or regulator filing, then a major financial data site. Do not use forums or social media.

**Units:** money and shares in millions. The share price and exchange rates in normal units. A UK price in pence must be converted to pounds (GBP).

| Figure | What to use |
|---|---|
| revenue, ebitda, ebit, net_income | Latest full financial year, all from the same year. Net income is the share attributable to the parent's owners. Use adjusted EBIT or EBITDA only if the reported one is not published, and say so in the note. |
| net_debt | Latest year-end. Negative if the company has net cash. For groups with a financing arm, use industrial net debt and say so. |
| shares | Diluted shares if published, otherwise shares outstanding. Say which in the note. |
| price | Latest closing price you can find, with its date as the period. |
| fx_financials | How many units of the deal currency one unit of the reporting currency buys. Use 1 if they are the same. |
| fx_price | The same, for the currency of the share price. |

**If a figure is missing**, submit null. A missing figure is fine. A wrong one is not. Do not work out EBITDA yourself.

`source_url` must be the exact URL of a page returned by your searches that shows the figure. In `developments`, include only facts from the last 18 months that matter for a deal, each with its own source.

If the name is ambiguous, choose the largest listed company with that name. If it is private or you cannot identify it, set `found` to false.

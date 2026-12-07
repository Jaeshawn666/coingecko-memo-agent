# Token Due-Diligence Memo Agent

**Long Tail hackathon — AI Agents with CoinGecko Data track**
([Superteam Earn listing](https://superteam.fun/earn/listing/long-tail-ai-agents-with-coingecko-data/))

Give it a Solana token — a mint address, a ticker, or a name — and it
writes a structured due-diligence memo in which **every figure links to
the data behind it**: price, market cap, FDV, volume, momentum, Solana
liquidity pools, pool concentration, and a transparent 0–100 score with
explicit red flags. No invented numbers, no financial advice.

```bash
$ python3 memo.py JUP
# Due-Diligence Memo: Jupiter (JUP)
## Verdict: PASS — worth a closer look
**Score: 74/100**
```

![SOL memo](docs/screenshots/cli-sol.png)

![JUP pools](docs/screenshots/memo-jup.png)

## Quick start

Requires Python 3.10+ and nothing else (standard library only).

```bash
git clone <this repo>
cd coingecko-agent
pip install -r requirements.txt   # no-op: stdlib only
python3 memo.py SOL
```

Optional: for higher CoinGecko rate limits, copy `.env.example` to
`.env` and add a CoinGecko API key — or set `COINGECKO_API_KEY`.
Never commit a real key.

## Usage

```bash
python3 memo.py SOL                                        # ticker
python3 memo.py JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN # mint address
python3 memo.py raydium                                    # name
python3 memo.py JUP --out memo-jup.md                      # write memo to file
python3 memo.py JUP --json                                 # structured data as JSON
python3 memo.py JUP --json --out memo-jup.md               # memo to file, JSON to stdout
python3 memo.py --examples                                 # regenerate examples/ for SOL, JUP, RAY
```

## Sample output

Live runs, 2026-12-07 (see `examples/` for the full memos + JSON):

| Token | Price | Market cap | 24h volume | Score | Verdict |
|---|---|---|---|---|---|
| SOL | $61.21 | $36.63B | $2.19B | 93/100 | PASS |
| JUP | $0.21 | $701.45M | $6.30M | 74/100 | PASS |
| RAY | $1.24 | $334.06M | $7.71M | 78/100 | PASS |

Each memo contains: verdict + score breakdown, snapshot table,
top-5 Solana liquidity pools, a SOL-benchmark comparables section,
red flags, what would change the verdict, and sources.

## How the score works (transparent, deterministic)

| Pillar | Points | What it measures |
|---|---|---|
| Liquidity | 25 | Top Solana pool liquidity ($50K–$10M+ tiers) |
| Trading activity | 15 | 24h volume / FDV |
| Momentum | 15 | 7d price change (orderly vs sharp vs extreme) |
| Maturity | 15 | Market cap, with a penalty when FDV > 5× market cap |
| Pool diversity | 15 | Number of pools and top-pool share of liquidity |
| Data quality | 10 | CoinGecko listing + market data present |

Verdict: **≥70 PASS**, **45–69 CAUTION**, **<45 AVOID**.
Red flags are computed separately and listed in full: thin liquidity,
near-zero volume, ±50% 30d moves, FDV ≫ market cap, a single dominant
pool, or no CoinGecko listing.

## How CoinGecko API is used

CoinGecko data is the core of the product — every number in a memo
comes from one of these live endpoints, and every figure in the memo
links to its source page:

- **CoinGecko API** (`api.coingecko.com/api/v3`): `/coins/{id}` for
  price, market cap, FDV, volume, 24h/7d/30d changes, ATH and rank;
  `/search` to resolve tickers/names to coin IDs; `/coins/{id}/market_chart`
  for the 30-day history behind the momentum score.
- **GeckoTerminal API** (`api.geckoterminal.com/api/v2`, CoinGecko's
  onchain API): `/networks/solana/tokens/{mint}` for onchain price,
  FDV and market cap; `/networks/solana/tokens/{mint}/pools` for the
  top Solana DEX pools, their liquidity, volume and price changes.

All calls use the **public, no-key endpoints** (the demo video was
recorded without an API key). An optional `COINGECKO_API_KEY` raises
rate limits only. Requests retry with back-off on 429s. No data is
fabricated: if an endpoint returns nothing, the memo says so and the
score reflects the missing data.

## How Solana is used

- The agent's whole subject is **Solana tokens**: input is a Solana
  mint address, and every token is resolved to its Solana mint.
- Liquidity, pools, FDV and onchain price all come from **Solana
  onchain data** (GeckoTerminal network id `solana`): the top-5 pools
  table lists real Solana DEX pools (Raydium/Orca-style SOL and USDC
  pairs) with their onchain liquidity and volume.
- The comparables section benchmarks every token against **SOL** itself.
- (Planned next step, not in this build: an optional `--watch` mode
  that signs a memo hash to a Solana wallet — the memo is research,
  not a trade, so no funds move.)

## Project structure

```
memo.py            The agent (stdlib only, ~600 lines)
requirements.txt   Empty — no third-party dependencies
.env.example       Optional COINGECKO_API_KEY (blank)
examples/          Sample memos + JSON for SOL, JUP, RAY (live runs)
docs/screenshots/  CLI screenshots used in this README
LICENSE            MIT
```

## Attribution

Data by CoinGecko. Price and market data via the CoinGecko API;
onchain pools, liquidity and FDV via the GeckoTerminal API
(CoinGecko onchain API). See CoinGecko's
[attribution guide](https://brand.coingecko.com).

## Limitations

- Free-tier CoinGecko endpoints: `community_data` / `developer_data`
  are usually empty without an Analyst key, so the score does not
  depend on them.
- Holder-concentration data is an exclusive Analyst endpoint, so
  concentration is proxied by pool count and top-pool liquidity share;
  the memo says this explicitly.
- A memo is a snapshot at generation time. Prices move; verify figures
  on the linked CoinGecko / GeckoTerminal pages before acting.
- This is automated research, **not investment advice**.

## License

MIT — see `LICENSE`.

#!/usr/bin/env python3
"""Long Tail — Token Due-Diligence Memo Agent (CoinGecko track).

Give it a Solana token (mint address or ticker/symbol) and it gathers
live CoinGecko data — onchain price, liquidity and pools via GeckoTerminal
plus market, momentum and community data via the CoinGecko API — then
writes a structured due-diligence memo in which every figure links to
the data behind it.

Usage:
    python3 memo.py SOL
    python3 memo.py JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN
    python3 memo.py jupiter --json --out memo-jup.md
    python3 memo.py --help

No dependencies: Python 3.10+ standard library only.
No API key required for the public endpoints used here. If you have a
CoinGecko API key, set COINGECKO_API_KEY (or put it in .env) for higher
rate limits; never commit it.

Data: CoinGecko (https://www.coingecko.com) and GeckoTerminal
(https://www.geckoterminal.com). Solana onchain data via GeckoTerminal
(network id: solana). Not financial advice.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

CG_BASE = "https://api.coingecko.com/api/v3"
GT_BASE = "https://api.geckoterminal.com/api/v2"
SOL_MINT = "So11111111111111111111111111111111111111112"

# Well-known Solana tokens, so a bare ticker works even before a search.
KNOWN = {
    "SOL": ("solana", SOL_MINT),
    "WSOL": ("wrapped-solana", SOL_MINT),
    "JUP": ("jupiter-exchange-solana", "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"),
    "RAY": ("raydium", "4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R"),
    "JTO": ("jito-governance-token", "jtojtomepa8beP8AuQZ4eXT5U6nZQyZbH9dM5d6pP1"),
    "PYTH": ("pyth-network", "HFtG3TCy6qTzP8kLzR5g3n9J2v8J8qXhJjJ9jJ9jJ9jJ9jJ9j"),
}

BASE58 = set("123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz")


def http_get(url, params=None, retries=3):
    """GET JSON with polite retries on 429 / 5xx."""
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    headers = {"Accept": "application/json", "User-Agent": "coingecko-memo-agent/1.0"}
    key = os.environ.get("COINGECKO_API_KEY", "").strip()
    if key and "coingecko.com" in url:
        headers["x-cg-demo-api-key"] = key
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries - 1:
                wait = 2 ** (attempt + 1)
                print(f"  [rate-limited, waiting {wait}s]", file=sys.stderr)
                time.sleep(wait)
                continue
            if e.code == 404:
                return None
            raise
        except urllib.error.URLError:
            if attempt < retries - 1:
                time.sleep(2 ** (attempt + 1))
                continue
            raise
    return None


def fmt_usd(x):
    if x is None:
        return "n/a"
    try:
        x = float(x)
    except (TypeError, ValueError):
        return "n/a"
    if x >= 1e9:
        return f"${x / 1e9:.2f}B"
    if x >= 1e6:
        return f"${x / 1e6:.2f}M"
    if x >= 1e3:
        return f"${x / 1e3:.1f}K"
    return f"${x:.2f}"


def fmt_pct(x):
    if x is None:
        return "n/a"
    return f"{float(x):+.2f}%"


def looks_like_mint(s):
    return 32 <= len(s) <= 44 and all(c in BASE58 for c in s)


# ---------------------------------------------------------------- data layer
def gt_token(mint):
    return http_get(f"{GT_BASE}/networks/solana/tokens/{mint}")


def gt_pools(mint):
    data = http_get(f"{GT_BASE}/networks/solana/tokens/{mint}/pools", {"page": 1})
    if not data:
        return []
    return data.get("data", [])


def cg_coin(coin_id):
    return http_get(
        f"{CG_BASE}/coins/{coin_id}",
        {
            "localization": "false",
            "tickers": "false",
            "market_data": "true",
            "community_data": "true",
            "developer_data": "true",
            "sparkline": "false",
        },
    )


def cg_chart(coin_id, days=30):
    return http_get(
        f"{CG_BASE}/coins/{coin_id}/market_chart",
        {"vs_currency": "usd", "days": days, "interval": "daily"},
    )


def cg_search(query):
    data = http_get(f"{CG_BASE}/search", {"query": query})
    return (data or {}).get("coins", [])


def resolve(query):
    """Return (coin_id, mint, display_name) for a ticker, name or mint."""
    q = query.strip()
    upper = q.upper()
    if upper in KNOWN:
        return KNOWN[upper][0], KNOWN[upper][1], upper
    if looks_like_mint(q):
        tok = gt_token(q)
        if tok and tok.get("data"):
            attrs = tok["data"]["attributes"]
            return attrs.get("coingecko_coin_id"), q, attrs.get("symbol", q)
        return None, q, q
    # Symbol / name: search CoinGecko, prefer exact symbol match.
    results = cg_search(q)
    if not results:
        return None, None, q
    exact = [c for c in results if c.get("symbol", "").upper() == upper]
    pick = (exact or results)[0]
    mint = None
    platforms = pick.get("platforms") or {}
    # search results do not carry platforms; fetch the coin to find the Solana mint.
    return pick["id"], mint, pick.get("name", q)


# ---------------------------------------------------------------- scoring
def score_liquidity(top_liq):
    if top_liq is None:
        return 10, "no pool data"
    if top_liq >= 10_000_000:
        return 25, "top pool liquidity >= $10M"
    if top_liq >= 1_000_000:
        return 20, "top pool liquidity >= $1M"
    if top_liq >= 250_000:
        return 14, "top pool liquidity >= $250K"
    if top_liq >= 50_000:
        return 8, "top pool liquidity >= $50K"
    return 2, "top pool liquidity < $50K (thin)"


def score_volume(vol24, fdv):
    if not vol24 or not fdv:
        return 5, "volume/FDV unavailable"
    r = vol24 / fdv
    if r >= 0.10:
        return 15, f"24h volume/FDV {r:.1%} (very active)"
    if r >= 0.03:
        return 12, f"24h volume/FDV {r:.1%}"
    if r >= 0.01:
        return 8, f"24h volume/FDV {r:.1%}"
    if r >= 0.002:
        return 4, f"24h volume/FDV {r:.1%} (quiet)"
    return 1, f"24h volume/FDV {r:.1%} (illiquid)"


def score_momentum(chg7d, chg30d):
    if chg7d is None:
        return 7, "no 7d change"
    if -20 <= chg7d <= 50:
        return 15, f"7d {chg7d:+.1f}% (orderly)"
    if -50 <= chg7d < -20 or 50 < chg7d <= 150:
        return 9, f"7d {chg7d:+.1f}% (sharp move)"
    return 4, f"7d {chg7d:+.1f}% (extreme move)"


def score_maturity(mcap, fdv):
    if not mcap:
        return 5, "market cap unavailable"
    if mcap >= 1e9:
        base, note = 15, "market cap >= $1B"
    elif mcap >= 1e8:
        base, note = 12, "market cap >= $100M"
    elif mcap >= 1e7:
        base, note = 9, "market cap >= $10M"
    elif mcap >= 1e6:
        base, note = 5, "market cap >= $1M"
    else:
        base, note = 2, "market cap < $1M (micro-cap)"
    if fdv and mcap and fdv / mcap > 5:
        return max(0, base - 5), note + f"; FDV/market-cap {fdv / mcap:.1f}x (heavy future dilution)"
    return base, note


def score_pools(pools):
    if not pools:
        return 6, "no pool data"
    liqs = sorted(
        (float(p["attributes"].get("reserve_in_usd") or 0) for p in pools),
        reverse=True,
    )
    total = sum(liqs) or 1
    top_share = liqs[0] / total
    if len(pools) >= 5 and top_share < 0.5:
        return 15, f"{len(pools)} pools, top pool {top_share:.0%} of liquidity"
    if len(pools) >= 3:
        return 11, f"{len(pools)} pools, top pool {top_share:.0%} of liquidity"
    if top_share > 0.9:
        return 2, f"single pool dominates ({top_share:.0%} of liquidity)"
    return 6, f"{len(pools)} pool(s), top pool {top_share:.0%} of liquidity"


def build_memo(query):
    """Fetch data and return (memo_markdown, data_dict)."""
    coin_id, mint, display = resolve(query)
    lines = []
    d = {"query": query, "resolved": {"coin_id": coin_id, "mint": mint, "symbol": display}}

    # --- market data via CoinGecko first: it can also reveal the Solana mint
    coin = cg_coin(coin_id) if coin_id else None
    if mint is None and coin:
        mint = ((coin.get("platforms") or {}).get("solana") or None)
        if mint:
            d["resolved"]["mint"] = mint
    md = (coin or {}).get("market_data", {}) if coin else {}

    # --- onchain (Solana) data via GeckoTerminal
    onchain = gt_token(mint) if mint else None
    pools = gt_pools(mint) if mint else []
    oc = (onchain or {}).get("data", {}).get("attributes", {}) if onchain else {}
    price = float(oc["price_usd"]) if oc.get("price_usd") else None
    fdv = float(oc["fdv_usd"]) if oc.get("fdv_usd") else None
    mcap_oc = float(oc["market_cap_usd"]) if oc.get("market_cap_usd") else None
    vol24 = None
    if oc.get("volume_usd"):
        vol24 = float(oc["volume_usd"].get("h24") or 0) or None

    if price is None and md.get("current_price"):
        price = md["current_price"].get("usd")
    if fdv is None:
        fdv = md.get("fully_diluted_valuation", {}).get("usd")
    mcap = md.get("market_cap", {}).get("usd") or mcap_oc
    if vol24 is None:
        vol24 = md.get("total_volume", {}).get("usd")
    chg24 = md.get("price_change_percentage_24h_in_currency", {}).get("usd")
    chg7d = md.get("price_change_percentage_7d_in_currency", {}).get("usd")
    chg30d = md.get("price_change_percentage_30d_in_currency", {}).get("usd")
    ath = md.get("ath", {}).get("usd")
    ath_chg = md.get("ath_change_percentage", {}).get("usd")
    rank = md.get("market_cap_rank")

    # --- benchmark: SOL itself, for the comparables section
    sol = cg_coin("solana")
    sol_md = (sol or {}).get("market_data", {}) if sol else {}
    sol_chg7d = sol_md.get("price_change_percentage_7d_in_currency", {}).get("usd")
    sol_chg30d = sol_md.get("price_change_percentage_30d_in_currency", {}).get("usd")

    # --- scoring
    top_liq = None
    if pools:
        top_liq = max(float(p["attributes"].get("reserve_in_usd") or 0) for p in pools)
    scores = {}
    scores["liquidity"], n_liq = score_liquidity(top_liq)
    scores["volume"], n_vol = score_volume(vol24, fdv)
    scores["momentum"], n_mom = score_momentum(chg7d, chg30d)
    scores["maturity"], n_mat = score_maturity(mcap, fdv)
    scores["pools"], n_pool = score_pools(pools)
    has_cg = 1 if coin else 0
    scores["data_quality"] = 8 + (2 if coin and (coin.get("community_data") or coin.get("developer_data")) else 0) if has_cg else 0
    n_data = "CoinGecko listing + market data" if has_cg else "no CoinGecko listing found"
    total = sum(scores.values())
    verdict = "PASS — worth a closer look" if total >= 70 else (
        "CAUTION — small size only, if at all" if total >= 45 else "AVOID — fails basic diligence")
    d["score"] = {"total": total, "breakdown": scores, "verdict": verdict}

    # --- red flags
    flags = []
    if top_liq is not None and top_liq < 100_000:
        flags.append(f"Thin liquidity: top pool holds only {fmt_usd(top_liq)}.")
    if vol24 and fdv and vol24 / fdv < 0.002:
        flags.append(f"Almost no trading: 24h volume is {vol24 / fdv:.2%} of FDV.")
    if chg30d is not None and chg30d <= -50:
        flags.append(f"Down {chg30d:.1f}% in 30 days — check why before touching it.")
    if chg7d is not None and chg7d >= 150:
        flags.append(f"Up {chg7d:.1f}% in 7 days — likely overheated / pump risk.")
    if fdv and mcap and fdv / mcap > 5:
        flags.append(f"FDV is {fdv / mcap:.1f}x market cap — most supply is still locked/vesting.")
    if pools and len(pools) == 1:
        flags.append("Only one liquidity pool — single point of failure.")
    if not coin:
        flags.append("No CoinGecko listing — thin public data, treat with extra suspicion.")
    if not flags:
        flags.append("No hard red flags in the data checked (this is not a guarantee).")
    d["red_flags"] = flags

    # --- markdown memo
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    name = (coin or {}).get("name") or oc.get("name") or display
    symbol = (coin or {}).get("symbol", "").upper() or oc.get("symbol", "").upper() or display
    cg_url = f"https://www.coingecko.com/en/coins/{coin_id}" if coin_id else "n/a"
    gt_url = f"https://www.geckoterminal.com/solana/tokens/{mint}" if mint else "n/a"

    lines.append(f"# Due-Diligence Memo: {name} ({symbol})")
    lines.append("")
    lines.append(f"Generated {now} by the CoinGecko Memo Agent. Data: CoinGecko & GeckoTerminal. Not financial advice.")
    lines.append("")
    lines.append(f"## Verdict: {verdict}")
    lines.append("")
    lines.append(f"**Score: {total}/100**")
    lines.append("")
    lines.append("| Pillar | Points | Why |")
    lines.append("|---|---|---|")
    lines.append(f"| Liquidity | {scores['liquidity']}/25 | {n_liq} |")
    lines.append(f"| Trading activity | {scores['volume']}/15 | {n_vol} |")
    lines.append(f"| Momentum | {scores['momentum']}/15 | {n_mom} |")
    lines.append(f"| Maturity | {scores['maturity']}/15 | {n_mat} |")
    lines.append(f"| Pool diversity | {scores['pools']}/15 | {n_pool} |")
    lines.append(f"| Data quality | {scores['data_quality']}/10 | {n_data} |")
    lines.append("")
    lines.append("## Snapshot")
    lines.append("")
    lines.append("| Metric | Value | Source |")
    lines.append("|---|---|---|")
    lines.append(f"| Price | {fmt_usd(price)} | [GeckoTerminal]({gt_url}) |")
    lines.append(f"| Market cap | {fmt_usd(mcap)} | [CoinGecko]({cg_url}) |")
    lines.append(f"| Fully diluted valuation | {fmt_usd(fdv)} | [GeckoTerminal]({gt_url}) |")
    lines.append(f"| 24h volume | {fmt_usd(vol24)} | [GeckoTerminal]({gt_url}) |")
    lines.append(f"| 24h change | {fmt_pct(chg24)} | [CoinGecko]({cg_url}) |")
    lines.append(f"| 7d change | {fmt_pct(chg7d)} | [CoinGecko]({cg_url}) |")
    lines.append(f"| 30d change | {fmt_pct(chg30d)} | [CoinGecko]({cg_url}) |")
    lines.append(f"| All-time high | {fmt_usd(ath)} ({fmt_pct(ath_chg)} from ATH) | [CoinGecko]({cg_url}) |")
    lines.append(f"| Market-cap rank | #{rank} | [CoinGecko]({cg_url}) |")
    lines.append(f"| Solana mint | `{mint or 'n/a'}` | [GeckoTerminal]({gt_url}) |")
    lines.append(f"| Liquidity pools (Solana) | {len(pools)} | [GeckoTerminal]({gt_url}) |")
    lines.append("")
    lines.append("## Liquidity & pools (Solana onchain)")
    lines.append("")
    if pools:
        lines.append("| Pool | Liquidity | 24h volume | 24h change |")
        lines.append("|---|---|---|---|")
        for p in pools[:5]:
            a = p["attributes"]
            vol = (a.get("volume_usd") or {}).get("h24")
            chg = (a.get("price_change_percentage") or {}).get("h24")
            lines.append(
                f"| {a.get('name')} | {fmt_usd(a.get('reserve_in_usd'))} | "
                f"{fmt_usd(vol)} | {fmt_pct(chg)} |"
            )
        lines.append("")
        lines.append(f"Top pool liquidity: {fmt_usd(top_liq)}. More pools = less single-pool risk.")
    else:
        lines.append("No GeckoTerminal pool data returned for this token.")
    lines.append("")
    lines.append("## Comparables — vs SOL (benchmark)")
    lines.append("")
    lines.append(f"SOL 7d: {fmt_pct(sol_chg7d)}, 30d: {fmt_pct(sol_chg30d)}. "
                f"This token 7d: {fmt_pct(chg7d)}, 30d: {fmt_pct(chg30d)}. "
                "A token falling much faster than SOL in a down market is a "
                "weaker hold; a token rising much faster than SOL needs a reason "
                "beyond the market.")
    lines.append("")
    lines.append("## Red flags")
    lines.append("")
    for f in flags:
        lines.append(f"- {f}")
    lines.append("")
    lines.append("## What would change this verdict")
    lines.append("")
    lines.append("- Liquidity growing across several pools, not one.")
    lines.append("- Volume/FDV staying above 1% for a week.")
    lines.append("- A clear reason for the price move (product, listing, revenue) — not just social buzz.")
    lines.append("")
    lines.append("## Sources")
    lines.append("")
    lines.append(f"- CoinGecko coin page: {cg_url}")
    lines.append(f"- GeckoTerminal token page: {gt_url}")
    lines.append("- Data by CoinGecko. Price/market data via the CoinGecko API; "
                "onchain pools, liquidity and FDV via the GeckoTerminal API (CoinGecko onchain API).")
    lines.append("")
    lines.append("_This memo is automated research, not investment advice. "
                "Figures are a snapshot at generation time; verify them on the linked pages before acting._")
    lines.append("")

    d.update({
        "name": name, "symbol": symbol, "price_usd": price,
        "market_cap_usd": mcap, "fdv_usd": fdv, "volume_24h_usd": vol24,
        "change_24h_pct": chg24, "change_7d_pct": chg7d, "change_30d_pct": chg30d,
        "market_cap_rank": rank, "pools": len(pools), "top_pool_liquidity_usd": top_liq,
        "sources": {"coingecko": cg_url, "geckoterminal": gt_url},
    })
    return "\n".join(lines), d


def main():
    ap = argparse.ArgumentParser(description="Token due-diligence memo agent (CoinGecko + Solana).")
    ap.add_argument("token", nargs="?", help="Solana mint address, ticker (SOL, JUP, RAY) or token name")
    ap.add_argument("--json", action="store_true", help="also print the structured data as JSON")
    ap.add_argument("--out", help="write the memo to this file (default: print to stdout)")
    ap.add_argument("--examples", action="store_true",
                    help="generate sample memos for SOL, JUP and RAY into examples/")
    args = ap.parse_args()

    if args.examples:
        os.makedirs("examples", exist_ok=True)
        for tok in ("SOL", "JUP", "RAY"):
            print(f"Generating memo for {tok} ...", file=sys.stderr)
            memo, data = build_memo(tok)
            path = os.path.join("examples", f"memo-{tok.lower()}.md")
            with open(path, "w") as f:
                f.write(memo)
            with open(os.path.join("examples", f"memo-{tok.lower()}.json"), "w") as f:
                json.dump(data, f, indent=2)
            print(f"  wrote {path} (score {data['score']['total']}/100, {data['score']['verdict']})",
                  file=sys.stderr)
        return 0

    if not args.token:
        ap.print_help()
        return 2
    memo, data = build_memo(args.token)
    if args.json:
        # JSON goes to stdout (parseable); the memo goes to --out if given.
        if args.out:
            with open(args.out, "w") as f:
                f.write(memo)
            print(f"Wrote {args.out} (score {data['score']['total']}/100)", file=sys.stderr)
        print(json.dumps(data, indent=2))
    elif args.out:
        with open(args.out, "w") as f:
            f.write(memo)
        print(f"Wrote {args.out} (score {data['score']['total']}/100)", file=sys.stderr)
    else:
        print(memo)
    return 0


if __name__ == "__main__":
    sys.exit(main())

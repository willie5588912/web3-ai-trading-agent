#!/usr/bin/env python3
"""
Market Snapshot — gathers all market data and prints a summary.
No LLM calls. Designed to be read by Claude Code for trading decisions.

Usage: python market_snapshot.py
"""

import os
import sys
import json
import time

root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, root_dir)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from web3 import Web3
from config import (
    BASE_RPC_URL, PRIVATE_KEY,
    UNISWAP_V4_UNIVERSAL_ROUTER, UNISWAP_V4_POSITION_MANAGER,
    UNISWAP_V4_STATE_VIEW, UNISWAP_V4_POOL_MANAGER,
    BASE_USDC_ADDRESS, ETH_ADDRESS, WETH_ADDRESS,
)
from uniswap_v4_swapper import UniswapV4Swapper
from market_data_fetcher import MarketDataFetcher

import logging
logging.basicConfig(level=logging.WARNING)
# Silence all library loggers
for name in ['uniswap_v4_swapper', 'market_data_fetcher', 'httpx', 'urllib3']:
    logging.getLogger(name).setLevel(logging.ERROR)


def main():
    # Connect to Base
    w3 = Web3(Web3.HTTPProvider(BASE_RPC_URL))
    if not w3.is_connected():
        print("ERROR: Cannot connect to Base RPC")
        sys.exit(1)

    # Init swapper (for price + balances)
    config = {
        'BASE_USDC_ADDRESS': BASE_USDC_ADDRESS,
        'ETH_ADDRESS': ETH_ADDRESS,
        'WETH_ADDRESS': WETH_ADDRESS,
        'UNISWAP_V4_UNIVERSAL_ROUTER': UNISWAP_V4_UNIVERSAL_ROUTER,
        'UNISWAP_V4_POSITION_MANAGER': UNISWAP_V4_POSITION_MANAGER,
        'UNISWAP_V4_STATE_VIEW': UNISWAP_V4_STATE_VIEW,
        'UNISWAP_V4_POOL_MANAGER': UNISWAP_V4_POOL_MANAGER,
    }
    swapper = UniswapV4Swapper(w3, PRIVATE_KEY, config)

    # Pool price
    eth_price = swapper.get_eth_price()

    # Wallet balances
    balances = swapper.get_balances()
    eth_bal = balances["ETH"]
    usdc_bal = balances["USDC"]
    total_usd = eth_bal * eth_price + usdc_bal
    eth_pct = (eth_bal * eth_price / total_usd * 100) if total_usd > 0 else 0

    # External market data
    fetcher = MarketDataFetcher()
    external = fetcher.format_for_llm_prompt()

    # Output
    print("=" * 60)
    print(f"MARKET SNAPSHOT — {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)
    print()
    print(f"Pool ETH Price:  ${eth_price:,.2f}")
    print()
    print("--- WALLET ---")
    print(f"ETH:   {eth_bal:.8f}  (${eth_bal * eth_price:.2f})")
    print(f"USDC:  {usdc_bal:.6f}  (${usdc_bal:.2f})")
    print(f"Total: ${total_usd:.2f}  ({eth_pct:.1f}% ETH / {100-eth_pct:.1f}% USDC)")
    print()
    print("--- EXTERNAL MARKET DATA ---")
    print(external)
    print()
    print("=" * 60)


if __name__ == "__main__":
    main()

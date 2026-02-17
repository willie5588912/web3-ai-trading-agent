#!/usr/bin/env python3
"""
Execute Swap — executes a trade on Uniswap V4.
Designed to be called by Claude Code after analyzing market_snapshot output.

Usage:
  python execute_swap.py buy 2.50    # Buy ETH with 2.50 USDC
  python execute_swap.py sell 0.001  # Sell 0.001 ETH for USDC
"""

import os
import sys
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

import logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')


def main():
    if len(sys.argv) < 3:
        print("Usage:")
        print("  python execute_swap.py buy <USDC_amount>   # Buy ETH with USDC")
        print("  python execute_swap.py sell <ETH_amount>    # Sell ETH for USDC")
        sys.exit(1)

    action = sys.argv[1].lower()
    amount = float(sys.argv[2])

    if action not in ("buy", "sell"):
        print(f"ERROR: Unknown action '{action}'. Use 'buy' or 'sell'.")
        sys.exit(1)

    if amount <= 0:
        print("ERROR: Amount must be positive.")
        sys.exit(1)

    # Connect to Base
    w3 = Web3(Web3.HTTPProvider(BASE_RPC_URL))
    if not w3.is_connected():
        print("ERROR: Cannot connect to Base RPC")
        sys.exit(1)

    # Init swapper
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

    # Get balances before
    balances_before = swapper.get_balances()
    eth_price = swapper.get_eth_price()

    print("=" * 50)
    print(f"BEFORE: {balances_before['ETH']:.8f} ETH, {balances_before['USDC']:.6f} USDC")
    print(f"ETH Price: ${eth_price:,.2f}")
    print("=" * 50)

    if action == "buy":
        # Buy ETH with USDC
        if amount > balances_before['USDC'] * 0.99:
            print(f"WARNING: Requested {amount} USDC but only have {balances_before['USDC']:.6f}. Using 95%.")
            amount = balances_before['USDC'] * 0.95

        print(f"Swapping {amount:.6f} USDC → ETH...")
        result = swapper.swap_usdc_to_eth(amount)
    else:
        # Sell ETH for USDC
        min_eth_reserve = 0.0005  # Keep for gas
        if amount > balances_before['ETH'] - min_eth_reserve:
            amount = max(0, balances_before['ETH'] - min_eth_reserve)
            print(f"Adjusted to {amount:.8f} ETH (reserving {min_eth_reserve} for gas)")

        print(f"Swapping {amount:.8f} ETH → USDC...")
        result = swapper.swap_eth_to_usdc(amount)

    print("=" * 50)

    if result["success"]:
        # Read final balances (swapper already waited 3s internally)
        balances_after = swapper.get_balances()
        eth_diff = balances_after['ETH'] - balances_before['ETH']
        usdc_diff = balances_after['USDC'] - balances_before['USDC']

        print("TRADE SUCCESSFUL")
        print(f"TX: {result['tx_hash']}")
        print(f"AFTER: {balances_after['ETH']:.8f} ETH, {balances_after['USDC']:.6f} USDC")

        if action == "buy":
            print(f"Spent: {abs(usdc_diff):.6f} USDC")
            print(f"Got:   {eth_diff:.8f} ETH")
            if abs(usdc_diff) > 0:
                print(f"Rate:  1 ETH = ${abs(usdc_diff)/eth_diff:,.2f}" if eth_diff > 0 else "")
        else:
            print(f"Spent: {abs(eth_diff):.8f} ETH")
            print(f"Got:   {usdc_diff:.6f} USDC")
            if abs(eth_diff) > 0:
                print(f"Rate:  1 ETH = ${usdc_diff/abs(eth_diff):,.2f}")
    else:
        print(f"TRADE FAILED: {result.get('error', 'Unknown error')}")

    print("=" * 50)


if __name__ == "__main__":
    main()

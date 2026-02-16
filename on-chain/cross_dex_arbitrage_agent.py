"""
Cross-DEX Arbitrage Agent
-------------------------
Monitors ETH/USDC price differences between Uniswap V4 and Aerodrome on Base,
and executes arbitrage trades when the spread exceeds combined fees + gas.

Usage:
    # Monitor spreads only (no trading):
    python cross_dex_arbitrage_agent.py --check-only

    # Run with limited iterations:
    python cross_dex_arbitrage_agent.py --iterations 100

    # Live arbitrage (default settings):
    python cross_dex_arbitrage_agent.py
"""

import os
import sys
import time
import argparse
import logging
from datetime import datetime
from web3 import Web3
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import box

root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, root_dir)

from config import (
    BASE_RPC_URL,
    LOCAL_RPC_URL,
    USE_FORK,
    PRIVATE_KEY,
    BASE_USDC_ADDRESS,
    ETH_ADDRESS,
    WETH_ADDRESS,
    UNISWAP_V4_POOL_MANAGER,
    UNISWAP_V4_POSITION_MANAGER,
    UNISWAP_V4_UNIVERSAL_ROUTER,
    UNISWAP_V4_STATE_VIEW,
    AERODROME_ROUTER,
    AERODROME_FACTORY,
    ARB_MIN_SPREAD_BPS,
    ARB_MAX_TRADE_ETH,
    ARB_CHECK_INTERVAL,
    ARB_SLIPPAGE_BPS,
)
from uniswap_v4_swapper import UniswapV4Swapper, ERC20_ABI
from aerodrome_swapper import AerodromeSwapper

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)
console = Console()


class CrossDexArbitrageAgent:
    """
    Compares ETH/USDC prices between Uniswap V4 and Aerodrome.
    When the spread exceeds the fee + gas threshold, executes:
      Buy on the cheaper DEX -> Sell on the expensive DEX.
    """

    def __init__(self):
        # ── Web3 setup ─────────────────────────────────────────────
        rpc_url = LOCAL_RPC_URL if USE_FORK else BASE_RPC_URL
        self.environment = "Foundry Anvil fork" if USE_FORK else "BASE mainnet"
        self.w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={'timeout': 30.0}))
        if not self.w3.is_connected():
            raise ConnectionError(f"Could not connect to {self.environment}")
        logger.info(f"Connected to {self.environment}: {rpc_url.split('/')[2] if '/' in rpc_url else rpc_url}")

        self.account = self.w3.eth.account.from_key(PRIVATE_KEY)
        self.address = self.account.address
        logger.info(f"Account: {self.address}")

        # ── Uniswap V4 swapper ────────────────────────────────────
        self.uni_swapper = UniswapV4Swapper(self.w3, PRIVATE_KEY, {
            'BASE_USDC_ADDRESS': BASE_USDC_ADDRESS,
            'ETH_ADDRESS': ETH_ADDRESS,
            'WETH_ADDRESS': WETH_ADDRESS,
            'UNISWAP_V4_UNIVERSAL_ROUTER': UNISWAP_V4_UNIVERSAL_ROUTER,
            'UNISWAP_V4_POSITION_MANAGER': UNISWAP_V4_POSITION_MANAGER,
            'UNISWAP_V4_STATE_VIEW': UNISWAP_V4_STATE_VIEW,
            'UNISWAP_V4_POOL_MANAGER': UNISWAP_V4_POOL_MANAGER,
        })

        # ── Aerodrome swapper ─────────────────────────────────────
        self.aero_swapper = AerodromeSwapper(
            self.w3,
            PRIVATE_KEY,
            router_address=AERODROME_ROUTER,
            factory_address=AERODROME_FACTORY,
            weth_address=WETH_ADDRESS,
            usdc_address=BASE_USDC_ADDRESS,
        )

        # USDC contract for balance checks
        self.usdc_contract = self.w3.eth.contract(
            address=Web3.to_checksum_address(BASE_USDC_ADDRESS),
            abi=ERC20_ABI,
        )

        # ── Tracking ──────────────────────────────────────────────
        self.trade_history = []
        self.total_profit_usdc = 0.0
        self.checks_count = 0
        self.arb_count = 0

    # ── Balance helpers ────────────────────────────────────────────

    def get_balances(self):
        eth_bal = self.w3.eth.get_balance(self.address) / 10**18
        usdc_bal = self.usdc_contract.functions.balanceOf(self.address).call() / 10**6
        return {"ETH": eth_bal, "USDC": usdc_bal}

    # ── Price fetching ─────────────────────────────────────────────

    def get_prices(self, trade_size_eth=None):
        """
        Fetch ETH/USDC prices from both DEXes.
        For Aerodrome, we query the actual output for our trade size to get
        the effective price (accounts for liquidity depth).

        Returns: (uni_price, aero_price) or (None, None) on error.
        """
        if trade_size_eth is None:
            trade_size_eth = ARB_MAX_TRADE_ETH

        trade_size_wei = int(trade_size_eth * 10**18)

        # Uniswap V4 price via StateView
        uni_price = self.uni_swapper.get_eth_price()

        # Aerodrome price via getAmountsOut (effective price for our trade size)
        aero_price = self.aero_swapper.get_eth_price_in_usdc(trade_size_wei)

        if uni_price is None or aero_price is None:
            logger.warning(f"Price fetch failed — Uniswap: {uni_price}, Aerodrome: {aero_price}")
            return None, None

        return uni_price, aero_price

    # ── Spread calculation ─────────────────────────────────────────

    @staticmethod
    def calculate_spread_bps(price_a, price_b):
        """Calculate spread in basis points between two prices."""
        avg = (price_a + price_b) / 2
        if avg == 0:
            return 0
        return abs(price_a - price_b) / avg * 10_000

    # ── Arbitrage execution ────────────────────────────────────────

    def execute_arbitrage(self, uni_price, aero_price, trade_size_eth):
        """
        Execute a two-leg arbitrage:
        - Buy ETH on the cheaper DEX
        - Sell ETH on the expensive DEX

        Returns: dict with trade details, or None on failure.
        """
        balances_before = self.get_balances()
        trade_size_wei = int(trade_size_eth * 10**18)
        slippage = ARB_SLIPPAGE_BPS / 10_000  # e.g. 0.001

        if aero_price < uni_price:
            # Aerodrome is cheaper -> buy ETH on Aerodrome, sell on Uniswap
            buy_dex, sell_dex = "Aerodrome", "Uniswap V4"

            # Leg 1: Buy ETH on Aerodrome (spend USDC)
            usdc_cost = trade_size_eth * aero_price
            # Scale down if we don't have enough USDC
            if balances_before["USDC"] < usdc_cost:
                usdc_cost = balances_before["USDC"] * 0.90  # Use 90% of available
                trade_size_eth = usdc_cost / aero_price
                trade_size_wei = int(trade_size_eth * 10**18)
                if usdc_cost < 1:
                    logger.warning(f"Insufficient USDC for arb. Have {balances_before['USDC']:.2f}")
                    return None
            usdc_cost_raw = int(usdc_cost * 10**6)
            min_eth_out = 0

            logger.info(f"Leg 1: Buy ~{trade_size_eth} ETH on Aerodrome for ~{usdc_cost:.2f} USDC")
            leg1 = self.aero_swapper.swap_usdc_to_eth(usdc_cost_raw, min_eth_out)
            if not leg1["success"]:
                logger.error(f"Leg 1 failed: {leg1.get('error')}")
                return None

            # Leg 2: Sell the ACTUAL ETH received (not the theoretical trade size)
            balances_mid = self.get_balances()
            eth_received = balances_mid["ETH"] - balances_before["ETH"]
            # Keep a small gas reserve
            sell_amount = max(0, eth_received - 0.0002)
            if sell_amount < 0.0001:
                logger.warning(f"ETH received too small to sell: {eth_received:.6f}")
                return None
            logger.info(f"Leg 2: Sell {sell_amount:.6f} ETH on Uniswap V4 (received {eth_received:.6f} from Leg 1)")
            leg2 = self.uni_swapper.swap_eth_to_usdc(sell_amount)
            if not leg2["success"]:
                logger.error(f"Leg 2 failed: {leg2.get('error')}")
                return None

        else:
            # Uniswap is cheaper -> buy ETH on Uniswap, sell on Aerodrome
            buy_dex, sell_dex = "Uniswap V4", "Aerodrome"

            # Leg 1: Buy ETH on Uniswap V4 (spend USDC)
            logger.info(f"Leg 1: Buy ~{trade_size_eth} ETH on Uniswap V4")
            usdc_cost = trade_size_eth * uni_price
            if balances_before["USDC"] < usdc_cost:
                # Try spending ETH directly — Uniswap supports it natively
                # Actually, for USDC->ETH direction on Uniswap
                usdc_to_spend = min(usdc_cost, balances_before["USDC"] * 0.95)
                if usdc_to_spend < 1:
                    logger.warning(f"Insufficient USDC. Need ~{usdc_cost:.2f}, have {balances_before['USDC']:.2f}")
                    return None
                leg1 = self.uni_swapper.swap_usdc_to_eth(usdc_to_spend)
            else:
                usdc_to_spend = min(usdc_cost, balances_before["USDC"] * 0.95)
                leg1 = self.uni_swapper.swap_usdc_to_eth(usdc_to_spend)

            if not leg1["success"]:
                logger.error(f"Leg 1 failed: {leg1.get('error')}")
                return None

            # Leg 2: Sell the ACTUAL ETH received from Leg 1
            balances_mid = self.get_balances()
            eth_received = balances_mid["ETH"] - balances_before["ETH"]
            sell_amount = max(0, eth_received - 0.0002)
            if sell_amount < 0.0001:
                logger.warning(f"ETH received too small to sell: {eth_received:.6f}")
                return None
            sell_amount_wei = int(sell_amount * 10**18)
            logger.info(f"Leg 2: Sell {sell_amount:.6f} ETH on Aerodrome (received {eth_received:.6f} from Leg 1)")
            leg2 = self.aero_swapper.swap_eth_to_usdc(sell_amount_wei, 0)
            if not leg2["success"]:
                logger.error(f"Leg 2 failed: {leg2.get('error')}")
                return None

        # Calculate profit
        balances_after = self.get_balances()
        usdc_delta = balances_after["USDC"] - balances_before["USDC"]
        eth_delta = balances_after["ETH"] - balances_before["ETH"]
        avg_price = (uni_price + aero_price) / 2
        profit_usdc = usdc_delta + (eth_delta * avg_price)

        self.total_profit_usdc += profit_usdc
        self.arb_count += 1

        trade_record = {
            "timestamp": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            "buy_dex": buy_dex,
            "sell_dex": sell_dex,
            "trade_size_eth": trade_size_eth,
            "uni_price": uni_price,
            "aero_price": aero_price,
            "spread_bps": self.calculate_spread_bps(uni_price, aero_price),
            "profit_usdc": profit_usdc,
            "usdc_delta": usdc_delta,
            "eth_delta": eth_delta,
        }
        self.trade_history.append(trade_record)
        return trade_record

    # ── Display ────────────────────────────────────────────────────

    def display_status(self, uni_price, aero_price, spread_bps):
        balances = self.get_balances()
        avg_price = (uni_price + aero_price) / 2 if uni_price and aero_price else 0
        total_value = balances["ETH"] * avg_price + balances["USDC"]

        # Price comparison table
        price_table = Table(title="Price Comparison", box=box.MINIMAL_HEAVY_HEAD)
        price_table.add_column("DEX", style="cyan")
        price_table.add_column("ETH Price (USDC)", justify="right")

        cheaper_uni = uni_price <= aero_price if uni_price and aero_price else False
        uni_style = "green" if cheaper_uni else ""
        aero_style = "green" if not cheaper_uni else ""

        price_table.add_row("Uniswap V4", f"${uni_price:,.2f}" if uni_price else "N/A", style=uni_style)
        price_table.add_row("Aerodrome", f"${aero_price:,.2f}" if aero_price else "N/A", style=aero_style)
        price_table.add_row("Spread", f"{spread_bps:.2f} bps", style="yellow" if spread_bps >= ARB_MIN_SPREAD_BPS else "dim")

        # Portfolio table
        port_table = Table(title="Portfolio", box=box.MINIMAL_HEAVY_HEAD)
        port_table.add_column("Asset", style="cyan")
        port_table.add_column("Balance", justify="right")
        port_table.add_column("Value (USD)", justify="right")
        port_table.add_row("ETH", f"{balances['ETH']:.6f}", f"${balances['ETH'] * avg_price:.2f}")
        port_table.add_row("USDC", f"{balances['USDC']:.2f}", f"${balances['USDC']:.2f}")
        port_table.add_row("Total", "", f"${total_value:.2f}")

        # Stats
        stats = (
            f"Checks: {self.checks_count} | "
            f"Arb trades: {self.arb_count} | "
            f"Total P&L: ${self.total_profit_usdc:+.4f} USDC | "
            f"Min spread: {ARB_MIN_SPREAD_BPS} bps | "
            f"Max trade: {ARB_MAX_TRADE_ETH} ETH"
        )

        console.print()
        console.print(price_table)
        console.print(port_table)
        console.print(Panel(stats, title="Arbitrage Stats", border_style="blue"))

        # Recent trades
        if self.trade_history:
            trade_table = Table(title="Recent Arb Trades", box=box.MINIMAL_HEAVY_HEAD)
            trade_table.add_column("Time")
            trade_table.add_column("Buy On")
            trade_table.add_column("Sell On")
            trade_table.add_column("Size (ETH)", justify="right")
            trade_table.add_column("Spread (bps)", justify="right")
            trade_table.add_column("Profit (USDC)", justify="right")

            for t in self.trade_history[-5:]:
                profit_style = "green" if t["profit_usdc"] > 0 else "red"
                trade_table.add_row(
                    t["timestamp"],
                    t["buy_dex"],
                    t["sell_dex"],
                    f"{t['trade_size_eth']:.4f}",
                    f"{t['spread_bps']:.1f}",
                    f"${t['profit_usdc']:+.4f}",
                    style=profit_style,
                )
            console.print(trade_table)

    # ── Main loop ──────────────────────────────────────────────────

    def run(self, check_only=False, iterations=None):
        """
        Main arbitrage loop.

        Args:
            check_only: If True, only monitor spreads without trading.
            iterations: Number of iterations (None = run indefinitely).
        """
        mode = "MONITOR ONLY" if check_only else "LIVE ARBITRAGE"
        trading_env = "FORK (safe)" if USE_FORK else "MAINNET (real funds!)"

        console.print(Panel(
            f"Cross-DEX Arbitrage Agent\n"
            f"Mode: {mode}\n"
            f"Environment: {trading_env}\n"
            f"DEXes: Uniswap V4 vs Aerodrome\n"
            f"Account: {self.address}\n"
            f"Min spread: {ARB_MIN_SPREAD_BPS} bps | Max trade: {ARB_MAX_TRADE_ETH} ETH",
            title="Arbitrage Bot",
            border_style="green" if check_only else "red",
        ))

        iteration = 0
        while iterations is None or iteration < iterations:
            try:
                self.checks_count += 1
                uni_price, aero_price = self.get_prices()

                if uni_price is None or aero_price is None:
                    logger.warning("Skipping — could not fetch prices from both DEXes")
                    time.sleep(ARB_CHECK_INTERVAL)
                    iteration += 1
                    continue

                spread_bps = self.calculate_spread_bps(uni_price, aero_price)

                # Display status every check
                self.display_status(uni_price, aero_price, spread_bps)

                if spread_bps >= ARB_MIN_SPREAD_BPS and not check_only:
                    logger.info(f"Arbitrage opportunity! Spread: {spread_bps:.1f} bps (threshold: {ARB_MIN_SPREAD_BPS} bps)")

                    # Determine trade size (scale to available balance)
                    balances = self.get_balances()
                    cheap_price = min(uni_price, aero_price)

                    # Make sure we have enough ETH for gas
                    # On Base, each tx costs ~0.000001-0.00001 ETH, so 0.0001 is plenty
                    if balances["ETH"] < 0.0001:
                        logger.warning("Insufficient ETH for gas")
                        time.sleep(ARB_CHECK_INTERVAL)
                        iteration += 1
                        continue

                    # Scale trade to what we can afford with USDC (use 90% to leave buffer)
                    max_from_usdc = (balances["USDC"] * 0.90) / cheap_price
                    trade_size = min(ARB_MAX_TRADE_ETH, max_from_usdc)
                    if trade_size < 0.0005:  # Minimum viable arb size
                        logger.warning(f"Trade size too small: {trade_size:.6f} ETH")
                        time.sleep(ARB_CHECK_INTERVAL)
                        iteration += 1
                        continue
                    logger.info(f"Trade size: {trade_size:.6f} ETH (~${trade_size * cheap_price:.2f})")

                    result = self.execute_arbitrage(uni_price, aero_price, trade_size)
                    if result:
                        profit_style = "green" if result["profit_usdc"] > 0 else "red"
                        console.print(f"[{profit_style}]Arb complete — Profit: ${result['profit_usdc']:+.4f} USDC[/{profit_style}]")
                    else:
                        console.print("[yellow]Arb execution failed[/yellow]")

                elif spread_bps >= ARB_MIN_SPREAD_BPS and check_only:
                    console.print(f"[yellow]Opportunity detected ({spread_bps:.1f} bps) but check-only mode[/yellow]")

            except KeyboardInterrupt:
                console.print("\n[yellow]Interrupted by user[/yellow]")
                break
            except Exception as e:
                logger.error(f"Error in arb loop: {e}")
                import traceback
                logger.error(traceback.format_exc())

            iteration += 1
            if iterations is not None and iteration >= iterations:
                break

            time.sleep(ARB_CHECK_INTERVAL)

        # Final summary
        console.print(Panel(
            f"Total checks: {self.checks_count}\n"
            f"Arb trades executed: {self.arb_count}\n"
            f"Total P&L: ${self.total_profit_usdc:+.4f} USDC",
            title="Session Summary",
            border_style="blue",
        ))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cross-DEX Arbitrage Agent (Uniswap V4 vs Aerodrome)")
    parser.add_argument("--check-only", action="store_true", help="Monitor spreads without trading")
    parser.add_argument("--iterations", type=int, default=None, help="Number of iterations (default: run indefinitely)")
    args = parser.parse_args()

    agent = CrossDexArbitrageAgent()
    agent.run(check_only=args.check_only, iterations=args.iterations)

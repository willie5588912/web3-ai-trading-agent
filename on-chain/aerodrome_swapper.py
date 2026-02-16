"""
Aerodrome DEX Swapper
---------------------
A module for executing swaps and getting price quotes on Aerodrome (Base's largest DEX).
Aerodrome uses a Uniswap V2-style Router interface with route tuples.

Router: 0xcF77a3Ba9A5CA399B7c97c74d54e5b1Beb874E43
Factory: 0x420dd381b31aef6683db6b902084cb0ffece40da
"""

import time
import logging
from web3 import Web3

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Aerodrome Router ABI (minimal — only the functions we need)
AERODROME_ROUTER_ABI = [
    {
        "inputs": [
            {"internalType": "uint256", "name": "amountIn", "type": "uint256"},
            {
                "components": [
                    {"internalType": "address", "name": "from", "type": "address"},
                    {"internalType": "address", "name": "to", "type": "address"},
                    {"internalType": "bool", "name": "stable", "type": "bool"},
                    {"internalType": "address", "name": "factory", "type": "address"}
                ],
                "internalType": "struct IRouter.Route[]",
                "name": "routes",
                "type": "tuple[]"
            }
        ],
        "name": "getAmountsOut",
        "outputs": [
            {"internalType": "uint256[]", "name": "amounts", "type": "uint256[]"}
        ],
        "stateMutability": "view",
        "type": "function"
    },
    {
        "inputs": [
            {"internalType": "uint256", "name": "amountOutMin", "type": "uint256"},
            {
                "components": [
                    {"internalType": "address", "name": "from", "type": "address"},
                    {"internalType": "address", "name": "to", "type": "address"},
                    {"internalType": "bool", "name": "stable", "type": "bool"},
                    {"internalType": "address", "name": "factory", "type": "address"}
                ],
                "internalType": "struct IRouter.Route[]",
                "name": "routes",
                "type": "tuple[]"
            },
            {"internalType": "address", "name": "to", "type": "address"},
            {"internalType": "uint256", "name": "deadline", "type": "uint256"}
        ],
        "name": "swapExactETHForTokens",
        "outputs": [
            {"internalType": "uint256[]", "name": "amounts", "type": "uint256[]"}
        ],
        "stateMutability": "payable",
        "type": "function"
    },
    {
        "inputs": [
            {"internalType": "uint256", "name": "amountIn", "type": "uint256"},
            {"internalType": "uint256", "name": "amountOutMin", "type": "uint256"},
            {
                "components": [
                    {"internalType": "address", "name": "from", "type": "address"},
                    {"internalType": "address", "name": "to", "type": "address"},
                    {"internalType": "bool", "name": "stable", "type": "bool"},
                    {"internalType": "address", "name": "factory", "type": "address"}
                ],
                "internalType": "struct IRouter.Route[]",
                "name": "routes",
                "type": "tuple[]"
            },
            {"internalType": "address", "name": "to", "type": "address"},
            {"internalType": "uint256", "name": "deadline", "type": "uint256"}
        ],
        "name": "swapExactTokensForETH",
        "outputs": [
            {"internalType": "uint256[]", "name": "amounts", "type": "uint256[]"}
        ],
        "stateMutability": "nonpayable",
        "type": "function"
    },
]

# ERC20 ABI for approval
ERC20_ABI = [
    {
        "inputs": [
            {"name": "spender", "type": "address"},
            {"name": "amount", "type": "uint256"}
        ],
        "name": "approve",
        "outputs": [{"name": "", "type": "bool"}],
        "stateMutability": "nonpayable",
        "type": "function"
    },
    {
        "inputs": [
            {"name": "owner", "type": "address"},
            {"name": "spender", "type": "address"}
        ],
        "name": "allowance",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function"
    },
    {
        "inputs": [{"name": "account", "type": "address"}],
        "name": "balanceOf",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function"
    },
]


class AerodromeSwapper:
    """Handles price queries and swaps on Aerodrome DEX"""

    def __init__(self, w3, private_key, router_address, factory_address, weth_address, usdc_address):
        self.w3 = w3
        self.account = w3.eth.account.from_key(private_key)
        self.address = self.account.address

        self.router_address = Web3.to_checksum_address(router_address)
        self.factory_address = Web3.to_checksum_address(factory_address)
        self.weth_address = Web3.to_checksum_address(weth_address)
        self.usdc_address = Web3.to_checksum_address(usdc_address)

        self.router = w3.eth.contract(address=self.router_address, abi=AERODROME_ROUTER_ABI)
        self.usdc_contract = w3.eth.contract(address=self.usdc_address, abi=ERC20_ABI)

        logger.info(f"Initialized AerodromeSwapper for account: {self.address}")

    def _eth_to_usdc_route(self):
        """Route tuple for WETH -> USDC (volatile pool)"""
        return [(self.weth_address, self.usdc_address, False, self.factory_address)]

    def _usdc_to_eth_route(self):
        """Route tuple for USDC -> WETH (volatile pool)"""
        return [(self.usdc_address, self.weth_address, False, self.factory_address)]

    # ── Price Queries (free, read-only) ────────────────────────────────

    def get_eth_price_in_usdc(self, eth_amount_wei=None):
        """
        Get the Aerodrome price: how much USDC for `eth_amount_wei` of ETH.
        Returns price as USDC per 1 ETH (float).
        """
        if eth_amount_wei is None:
            eth_amount_wei = 10**18  # Default: quote for 1 ETH

        try:
            amounts = self.router.functions.getAmountsOut(
                eth_amount_wei,
                self._eth_to_usdc_route()
            ).call()
            # amounts[0] = input (WETH), amounts[1] = output (USDC, 6 decimals)
            usdc_out = amounts[-1] / 10**6
            eth_in = eth_amount_wei / 10**18
            price = usdc_out / eth_in
            return price
        except Exception as e:
            logger.error(f"Aerodrome getAmountsOut (ETH->USDC) failed: {e}")
            return None

    def get_usdc_price_in_eth(self, usdc_amount=None):
        """
        Get the Aerodrome price: how much ETH for `usdc_amount` USDC.
        Returns ETH amount per 1 USDC (float).
        """
        if usdc_amount is None:
            usdc_amount = 1000  # Default: quote for 1000 USDC

        usdc_amount_raw = int(usdc_amount * 10**6)
        try:
            amounts = self.router.functions.getAmountsOut(
                usdc_amount_raw,
                self._usdc_to_eth_route()
            ).call()
            eth_out = amounts[-1] / 10**18
            price_per_usdc = eth_out / usdc_amount
            return price_per_usdc
        except Exception as e:
            logger.error(f"Aerodrome getAmountsOut (USDC->ETH) failed: {e}")
            return None

    # ── Swap Execution ─────────────────────────────────────────────────

    def swap_eth_to_usdc(self, eth_amount_wei, min_usdc_out_raw):
        """
        Swap ETH -> USDC on Aerodrome.

        Args:
            eth_amount_wei: Amount of ETH in wei
            min_usdc_out_raw: Minimum USDC output in raw units (6 decimals)

        Returns:
            dict with success, tx_hash, usdc_received
        """
        try:
            # Query expected output to set accurate min
            try:
                amounts = self.router.functions.getAmountsOut(
                    eth_amount_wei,
                    self._eth_to_usdc_route()
                ).call()
                expected_usdc_out = amounts[-1]
                safe_min_out = int(expected_usdc_out * 995 / 1000)  # 0.5% slippage
                min_usdc_out_raw = min(min_usdc_out_raw, safe_min_out)
                logger.info(f"Expected USDC out: {expected_usdc_out/10**6:.2f}, min after slippage: {min_usdc_out_raw/10**6:.2f}")
            except Exception as e:
                logger.warning(f"Could not query getAmountsOut, using provided min: {e}")

            deadline = int(time.time()) + 300
            tx = self.router.functions.swapExactETHForTokens(
                min_usdc_out_raw,
                self._eth_to_usdc_route(),
                self.address,
                deadline
            ).build_transaction({
                'from': self.address,
                'value': eth_amount_wei,
                'nonce': self.w3.eth.get_transaction_count(self.address),
                'gas': 300000,
                'gasPrice': self.w3.eth.gas_price,
                'chainId': self.w3.eth.chain_id,
            })

            signed = self.w3.eth.account.sign_transaction(tx, self.account.key)
            raw_tx = getattr(signed, 'rawTransaction', None) or getattr(signed, 'raw_transaction', None)
            tx_hash = self.w3.eth.send_raw_transaction(raw_tx)
            logger.info(f"Aerodrome ETH->USDC tx sent: {self.w3.to_hex(tx_hash)}")

            receipt = self.w3.eth.wait_for_transaction_receipt(tx_hash)
            if receipt['status'] == 1:
                # Read USDC balance change
                usdc_bal = self.usdc_contract.functions.balanceOf(self.address).call()
                return {
                    "success": True,
                    "tx_hash": self.w3.to_hex(tx_hash),
                    "receipt": receipt,
                }
            else:
                return {"success": False, "tx_hash": self.w3.to_hex(tx_hash), "error": "Transaction reverted"}
        except Exception as e:
            logger.error(f"Aerodrome swap_eth_to_usdc failed: {e}")
            return {"success": False, "error": str(e)}

    def swap_usdc_to_eth(self, usdc_amount_raw, min_eth_out_wei):
        """
        Swap USDC -> ETH on Aerodrome.

        Args:
            usdc_amount_raw: Amount of USDC in raw units (6 decimals)
            min_eth_out_wei: Minimum ETH output in wei

        Returns:
            dict with success, tx_hash
        """
        try:
            # Approve USDC for the router (exact amount)
            nonce = self.w3.eth.get_transaction_count(self.address)
            current_allowance = self.usdc_contract.functions.allowance(self.address, self.router_address).call()
            if current_allowance < usdc_amount_raw:
                approve_tx = self.usdc_contract.functions.approve(
                    self.router_address,
                    usdc_amount_raw
                ).build_transaction({
                    'from': self.address,
                    'nonce': nonce,
                    'gas': 100000,
                    'gasPrice': self.w3.eth.gas_price,
                    'chainId': self.w3.eth.chain_id,
                })
                signed_approve = self.w3.eth.account.sign_transaction(approve_tx, self.account.key)
                raw = getattr(signed_approve, 'rawTransaction', None) or getattr(signed_approve, 'raw_transaction', None)
                approve_hash = self.w3.eth.send_raw_transaction(raw)
                self.w3.eth.wait_for_transaction_receipt(approve_hash)
                nonce += 1  # Increment nonce after approve
                logger.info(f"USDC approved for Aerodrome Router")

            # Query expected output from the pool to set accurate min_eth_out
            try:
                amounts = self.router.functions.getAmountsOut(
                    usdc_amount_raw,
                    self._usdc_to_eth_route()
                ).call()
                expected_eth_out = amounts[-1]
                # Apply slippage to actual expected output (not the trade size)
                safe_min_out = int(expected_eth_out * 995 / 1000)  # 0.5% slippage
                min_eth_out_wei = min(min_eth_out_wei, safe_min_out)
                logger.info(f"Expected ETH out: {expected_eth_out/10**18:.6f}, min after slippage: {min_eth_out_wei/10**18:.6f}")
            except Exception as e:
                logger.warning(f"Could not query getAmountsOut, using provided min: {e}")

            deadline = int(time.time()) + 300
            tx = self.router.functions.swapExactTokensForETH(
                usdc_amount_raw,
                min_eth_out_wei,
                self._usdc_to_eth_route(),
                self.address,
                deadline
            ).build_transaction({
                'from': self.address,
                'nonce': nonce,
                'gas': 300000,
                'gasPrice': self.w3.eth.gas_price,
                'chainId': self.w3.eth.chain_id,
            })

            signed = self.w3.eth.account.sign_transaction(tx, self.account.key)
            raw_tx = getattr(signed, 'rawTransaction', None) or getattr(signed, 'raw_transaction', None)
            tx_hash = self.w3.eth.send_raw_transaction(raw_tx)
            logger.info(f"Aerodrome USDC->ETH tx sent: {self.w3.to_hex(tx_hash)}")

            receipt = self.w3.eth.wait_for_transaction_receipt(tx_hash)
            if receipt['status'] == 1:
                return {
                    "success": True,
                    "tx_hash": self.w3.to_hex(tx_hash),
                    "receipt": receipt,
                }
            else:
                return {"success": False, "tx_hash": self.w3.to_hex(tx_hash), "error": "Transaction reverted"}
        except Exception as e:
            logger.error(f"Aerodrome swap_usdc_to_eth failed: {e}")
            return {"success": False, "error": str(e)}

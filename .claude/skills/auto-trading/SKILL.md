---
name: auto-trading
description: Automated ETH/USDC trading on Base chain via Uniswap V4. Use when the user says "check market", "trade", "auto-trade", "market check", "run trading", or asks about the current market for trading purposes. Gathers market data (CoinGecko, Fear & Greed, DefiLlama, on-chain pool data), analyzes it, and auto-executes buy/sell/hold decisions.
---

# Auto Trading — ETH/USDC on Base (Uniswap V4)

Gather market data, analyze, and auto-execute trades. No external LLM API calls — Claude Code is the trading brain.

## Workflow

### 1. Gather Market Data

Run the snapshot script (takes ~25s):

```bash
cd /Users/weishih/flash-site/web3-ai-trading-agent && source .venv/bin/activate && python on-chain/market_snapshot.py 2>/dev/null
```

### 2. Analyze and Decide

Read the snapshot output and make a trading decision based on:

- **Price action**: ETH price, 24h/7d change, high/low range
- **Sentiment**: Fear & Greed Index (contrarian signal — extreme fear = potential buy, extreme greed = potential sell)
- **On-chain**: Base TVL trends, DEX volume, stablecoin flows
- **Portfolio**: Current ETH/USDC allocation and total value
- **News**: Any breaking crypto news

Decision framework:
- **BUY** (USDC → ETH): When sentiment is fearful, price shows support, and portfolio has USDC to deploy
- **SELL** (ETH → USDC): When sentiment is greedy, price shows resistance, or portfolio is overexposed to ETH
- **HOLD**: When signals are mixed, spread is too small, or position is already well-balanced

Risk rules:
- Never go 100% into either asset — keep at least 10% reserve
- Max single trade: 50% of the smaller balance
- If USDC balance < $0.50, cannot buy. If ETH value < $1, cannot sell meaningfully
- Keep at least 0.0005 ETH for gas

### 3. Execute Trade

If buying ETH (spend USDC):
```bash
cd /Users/weishih/flash-site/web3-ai-trading-agent && source .venv/bin/activate && python on-chain/execute_swap.py buy <USDC_AMOUNT>
```

If selling ETH (get USDC):
```bash
cd /Users/weishih/flash-site/web3-ai-trading-agent && source .venv/bin/activate && python on-chain/execute_swap.py sell <ETH_AMOUNT>
```

If holding, skip this step and report the analysis.

### 4. Report

After execution, provide a concise summary:
- Market conditions (1-2 sentences)
- Action taken and amounts
- Updated portfolio balances

"""
Market Data Fetcher for Crypto Trading Bot

Aggregates market data from multiple sources (CoinGecko, etc.) to provide
context for trading decisions. Designed to be extended with additional data sources.
"""

import requests
import time
import logging
import feedparser
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class MarketDataFetcher:
    """
    Fetches and aggregates market data from multiple sources.

    Currently supports:
    - CoinGecko API (free tier, no API key required)

    Designed to be extended with:
    - RSS feeds
    - Fear & Greed Index
    - DefiLlama metrics
    - On-chain data sources
    """

    # CoinGecko API configuration
    COINGECKO_BASE_URL = "https://api.coingecko.com/api/v3"
    ETHEREUM_ID = "ethereum"

    # RSS feed configuration
    RSS_FEEDS = {
        'Cointelegraph': 'https://cointelegraph.com/rss',
        'CoinDesk': 'https://www.coindesk.com/arc/outboundfeeds/rss/'
    }
    RSS_CACHE_TTL = 300  # 5 minutes
    RSS_TIME_FILTER_HOURS = 1  # Only show news from last 1 hour
    RSS_MAX_ITEMS = 10  # Max items to return

    # Fear & Greed Index configuration
    FEAR_GREED_API_URL = "https://api.alternative.me/fng/?limit=7"
    FEAR_GREED_CACHE_TTL = 3600  # 1 hour (updates daily)

    # DefiLlama configuration
    DEFILLAMA_BASE_TVL_URL = "https://api.llama.fi/v2/historicalChainTvl/Base"
    DEFILLAMA_STABLECOINS_URL = "https://stablecoins.llama.fi/stablecoinchains"
    DEFILLAMA_DEX_VOLUME_URL = "https://api.llama.fi/overview/dexs/base?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true&dataType=dailyVolume"
    DEFILLAMA_CACHE_TTL = 1800  # 30 minutes (DefiLlama updates hourly)

    # Rate limiting and caching
    DEFAULT_CACHE_TTL = 300  # 5 minutes
    RATE_LIMIT_DELAY = 4  # 4 seconds between calls (under 15 calls/min)

    def __init__(self, cache_ttl: int = DEFAULT_CACHE_TTL):
        """
        Initialize the MarketDataFetcher.

        Args:
            cache_ttl: Time-to-live for cached data in seconds (default: 300)
        """
        self.cache_ttl = cache_ttl
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._last_request_time = 0
        logger.info("MarketDataFetcher initialized with cache_ttl=%ds", cache_ttl)

    def _get_cached_or_fetch(self, cache_key: str, fetch_func, custom_ttl: Optional[int] = None) -> Optional[Any]:
        """
        Get data from cache if valid, otherwise fetch fresh data.

        Args:
            cache_key: Unique identifier for this cache entry
            fetch_func: Function to call if cache is invalid
            custom_ttl: Custom time-to-live in seconds (overrides default cache_ttl)

        Returns:
            Cached or freshly fetched data, or None on error
        """
        now = time.time()
        ttl = custom_ttl if custom_ttl is not None else self.cache_ttl

        # Check cache
        if cache_key in self._cache:
            cached_data = self._cache[cache_key]
            if now - cached_data['timestamp'] < ttl:
                logger.debug("Cache hit for %s", cache_key)
                return cached_data['data']

        # Rate limiting
        time_since_last_request = now - self._last_request_time
        if time_since_last_request < self.RATE_LIMIT_DELAY:
            sleep_time = self.RATE_LIMIT_DELAY - time_since_last_request
            logger.debug("Rate limiting: sleeping %.2fs", sleep_time)
            time.sleep(sleep_time)

        # Fetch fresh data
        try:
            data = fetch_func()
            self._cache[cache_key] = {
                'data': data,
                'timestamp': time.time()
            }
            self._last_request_time = time.time()
            logger.debug("Fetched and cached data for %s", cache_key)
            return data
        except Exception as e:
            logger.error("Error fetching data for %s: %s", cache_key, str(e))
            return None

    def _fetch_coingecko_market_data(self) -> Dict[str, Any]:
        """
        Fetch ETH market data from CoinGecko.

        Returns:
            Dict with price, volume, market cap, and price changes
        """
        url = f"{self.COINGECKO_BASE_URL}/coins/{self.ETHEREUM_ID}"
        params = {
            'localization': 'false',
            'tickers': 'false',
            'community_data': 'false',
            'developer_data': 'false',
            'sparkline': 'false'
        }

        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()

        # Extract relevant market data
        market_data = data.get('market_data', {})

        return {
            'price_usd': market_data.get('current_price', {}).get('usd'),
            'market_cap_usd': market_data.get('market_cap', {}).get('usd'),
            'total_volume_usd': market_data.get('total_volume', {}).get('usd'),
            'price_change_24h_percent': market_data.get('price_change_percentage_24h'),
            'price_change_7d_percent': market_data.get('price_change_percentage_7d'),
            'high_24h_usd': market_data.get('high_24h', {}).get('usd'),
            'low_24h_usd': market_data.get('low_24h', {}).get('usd'),
            'last_updated': data.get('last_updated')
        }

    def _fetch_coingecko_ohlcv(self, days: int = 1) -> List[List[float]]:
        """
        Fetch OHLCV (candlestick) data from CoinGecko.

        Args:
            days: Number of days of historical data (default: 1)

        Returns:
            List of [timestamp, open, high, low, close] data points
        """
        url = f"{self.COINGECKO_BASE_URL}/coins/{self.ETHEREUM_ID}/ohlc"
        params = {
            'vs_currency': 'usd',
            'days': days
        }

        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        return response.json()

    def _fetch_coingecko_trending(self) -> List[Dict[str, Any]]:
        """
        Fetch trending coins from CoinGecko.

        Returns:
            List of trending coin data
        """
        url = f"{self.COINGECKO_BASE_URL}/search/trending"

        response = requests.get(url, timeout=10)
        response.raise_for_status()
        data = response.json()

        # Extract trending coins
        coins = data.get('coins', [])
        return [
            {
                'name': coin.get('item', {}).get('name'),
                'symbol': coin.get('item', {}).get('symbol'),
                'market_cap_rank': coin.get('item', {}).get('market_cap_rank')
            }
            for coin in coins
        ]

    def get_coingecko_market_data(self) -> Dict[str, Any]:
        """
        Get ETH market data from CoinGecko with caching.

        Returns:
            Dict containing ETH price, volume, market cap, and price changes.
            Returns empty dict on error.
        """
        data = self._get_cached_or_fetch(
            'coingecko_market_data',
            self._fetch_coingecko_market_data
        )

        if data is None:
            logger.warning("Failed to fetch CoinGecko market data, returning empty dict")
            return {}

        return data

    def get_coingecko_trending(self) -> List[Dict[str, Any]]:
        """
        Get trending coins from CoinGecko with caching.

        Returns:
            List of trending coins. Returns empty list on error.
        """
        data = self._get_cached_or_fetch(
            'coingecko_trending',
            self._fetch_coingecko_trending
        )

        if data is None:
            logger.warning("Failed to fetch CoinGecko trending data, returning empty list")
            return []

        return data

    def get_coingecko_ohlcv(self, days: int = 1) -> List[List[float]]:
        """
        Get ETH OHLCV data from CoinGecko with caching.

        Args:
            days: Number of days of historical data (default: 1)

        Returns:
            List of OHLCV data points. Returns empty list on error.
        """
        cache_key = f'coingecko_ohlcv_{days}d'

        data = self._get_cached_or_fetch(
            cache_key,
            lambda: self._fetch_coingecko_ohlcv(days)
        )

        if data is None:
            logger.warning("Failed to fetch CoinGecko OHLCV data, returning empty list")
            return []

        return data

    def _fetch_rss_news(self) -> List[Dict[str, Any]]:
        """
        Fetch and parse RSS feeds from crypto news sources.

        Returns:
            List of news items with title, source, published date, and link,
            filtered to last hour and sorted by newest first
        """
        all_news = []
        now = datetime.now(timezone.utc)
        cutoff_time = now.timestamp() - (self.RSS_TIME_FILTER_HOURS * 3600)

        for source_name, feed_url in self.RSS_FEEDS.items():
            try:
                logger.debug(f"Fetching RSS feed from {source_name}...")
                feed = feedparser.parse(feed_url)

                if feed.bozo:
                    # bozo flag indicates a malformed feed, but we can still try to use it
                    logger.warning(f"Feed from {source_name} may be malformed: {feed.bozo_exception}")

                for entry in feed.entries:
                    try:
                        # Parse published date
                        published_dt = None
                        published_timestamp = None

                        if hasattr(entry, 'published_parsed') and entry.published_parsed:
                            published_timestamp = time.mktime(entry.published_parsed)
                            published_dt = datetime.fromtimestamp(published_timestamp, tz=timezone.utc)
                        elif hasattr(entry, 'updated_parsed') and entry.updated_parsed:
                            published_timestamp = time.mktime(entry.updated_parsed)
                            published_dt = datetime.fromtimestamp(published_timestamp, tz=timezone.utc)

                        # Filter by time
                        if published_timestamp and published_timestamp >= cutoff_time:
                            news_item = {
                                'title': entry.get('title', 'No title'),
                                'source': source_name,
                                'published': published_dt.isoformat() if published_dt else None,
                                'published_timestamp': published_timestamp,
                                'link': entry.get('link', '')
                            }
                            all_news.append(news_item)

                    except Exception as e:
                        logger.warning(f"Error parsing entry from {source_name}: {e}")
                        continue

                logger.info(f"Successfully fetched {len([n for n in all_news if n['source'] == source_name])} recent items from {source_name}")

            except Exception as e:
                logger.error(f"Failed to fetch RSS feed from {source_name}: {e}")
                continue

        # Sort by newest first and limit to max items
        all_news.sort(key=lambda x: x.get('published_timestamp', 0), reverse=True)
        all_news = all_news[:self.RSS_MAX_ITEMS]

        # Remove the timestamp field from the final output (used only for sorting)
        for item in all_news:
            item.pop('published_timestamp', None)

        logger.info(f"Returning {len(all_news)} news items from last {self.RSS_TIME_FILTER_HOURS} hour(s)")
        return all_news

    def get_rss_news(self) -> List[Dict[str, Any]]:
        """
        Get recent crypto news from RSS feeds with caching.

        Returns:
            List of news items from the last hour, sorted by newest first.
            Returns empty list on error.
        """
        data = self._get_cached_or_fetch(
            'rss_news',
            self._fetch_rss_news
        )

        if data is None:
            logger.warning("Failed to fetch RSS news, returning empty list")
            return []

        return data

    def _fetch_fear_greed_index(self) -> Dict[str, Any]:
        """
        Fetch Fear & Greed Index from alternative.me API.

        Returns:
            Dict with current value, label, and 7-day history
        """
        response = requests.get(self.FEAR_GREED_API_URL, timeout=10)
        response.raise_for_status()
        data = response.json()

        # The API returns data in descending order (newest first)
        raw_data = data.get('data', [])

        if not raw_data:
            raise ValueError("No data returned from Fear & Greed API")

        # Current (most recent) value
        current = raw_data[0]

        # Build history list (newest to oldest)
        history = [
            {
                'value': int(item.get('value', 0)),
                'label': item.get('value_classification', 'Unknown'),
                'date': item.get('timestamp', '')
            }
            for item in raw_data
        ]

        return {
            'value': int(current.get('value', 0)),
            'label': current.get('value_classification', 'Unknown'),
            'history': history
        }

    def get_fear_greed_index(self) -> Optional[Dict[str, Any]]:
        """
        Get Fear & Greed Index with caching.

        Returns:
            Dict containing current value, label, and 7-day history.
            Returns None on error.
        """
        data = self._get_cached_or_fetch(
            'fear_greed_index',
            self._fetch_fear_greed_index,
            custom_ttl=self.FEAR_GREED_CACHE_TTL
        )

        if data is None:
            logger.warning("Failed to fetch Fear & Greed Index, returning None")
            return None

        return data

    def _format_large_number(self, num: Optional[float]) -> str:
        """
        Format large numbers with B/M/K suffixes for readability.

        Args:
            num: Number to format (can be None)

        Returns:
            Formatted string like "$1.50B", "$890.0M", "$45.0K", or "N/A"
        """
        if num is None:
            return "N/A"

        abs_num = abs(num)

        if abs_num >= 1_000_000_000:
            return f"${num / 1_000_000_000:.2f}B"
        elif abs_num >= 1_000_000:
            return f"${num / 1_000_000:.1f}M"
        elif abs_num >= 1_000:
            return f"${num / 1_000:.1f}K"
        else:
            return f"${num:.2f}"

    def _fetch_defi_llama_data(self) -> Dict[str, Any]:
        """
        Fetch on-chain metrics from DefiLlama API.

        Returns:
            Dict with Base chain TVL, stablecoin market cap, and DEX volume
        """
        result = {
            'base_tvl': None,
            'base_tvl_change_24h': None,
            'base_stablecoin_mcap': None,
            'base_dex_volume_24h': None
        }

        # Fetch Base chain TVL
        try:
            response = requests.get(self.DEFILLAMA_BASE_TVL_URL, timeout=10)
            response.raise_for_status()
            tvl_data = response.json()

            if tvl_data and len(tvl_data) >= 2:
                # Get the latest and previous day's TVL
                latest = tvl_data[-1]
                previous = tvl_data[-2]

                result['base_tvl'] = latest.get('tvl')

                # Calculate 24h change percentage
                if latest.get('tvl') and previous.get('tvl'):
                    latest_tvl = latest['tvl']
                    previous_tvl = previous['tvl']
                    change = ((latest_tvl - previous_tvl) / previous_tvl) * 100
                    result['base_tvl_change_24h'] = change

            logger.info("Successfully fetched Base chain TVL from DefiLlama")
        except Exception as e:
            logger.error(f"Failed to fetch Base chain TVL: {e}")

        # Fetch stablecoin data
        try:
            response = requests.get(self.DEFILLAMA_STABLECOINS_URL, timeout=10)
            response.raise_for_status()
            stablecoin_data = response.json()

            # Find Base chain in the response
            for chain in stablecoin_data:
                if chain.get('gecko_id') == 'base' or chain.get('name') == 'Base':
                    result['base_stablecoin_mcap'] = chain.get('totalCirculatingUSD', {}).get('peggedUSD')
                    break

            logger.info("Successfully fetched Base stablecoin data from DefiLlama")
        except Exception as e:
            logger.error(f"Failed to fetch Base stablecoin data: {e}")

        # Fetch DEX volume data
        try:
            response = requests.get(self.DEFILLAMA_DEX_VOLUME_URL, timeout=10)
            response.raise_for_status()
            dex_data = response.json()

            # Get total 24h volume
            if 'total24h' in dex_data:
                result['base_dex_volume_24h'] = dex_data['total24h']

            logger.info("Successfully fetched Base DEX volume from DefiLlama")
        except Exception as e:
            logger.error(f"Failed to fetch Base DEX volume: {e}")

        return result

    def get_defi_llama_data(self) -> Dict[str, Any]:
        """
        Get on-chain metrics from DefiLlama with caching.

        Returns:
            Dict containing Base chain TVL, TVL change, stablecoin market cap,
            and DEX volume. Returns dict with None values on error.
        """
        data = self._get_cached_or_fetch(
            'defi_llama_data',
            self._fetch_defi_llama_data,
            custom_ttl=self.DEFILLAMA_CACHE_TTL
        )

        if data is None:
            logger.warning("Failed to fetch DefiLlama data, returning None values")
            return {
                'base_tvl': None,
                'base_tvl_change_24h': None,
                'base_stablecoin_mcap': None,
                'base_dex_volume_24h': None
            }

        return data

    def get_all_market_data(self) -> Dict[str, Any]:
        """
        Aggregate market data from all available sources.

        Returns:
            Dict containing data from all sources:
            - coingecko: Market data, trending coins, OHLCV
            - news: Recent crypto news from RSS feeds
            - fear_greed: Fear & Greed Index with history
            - defi_llama: On-chain metrics from DefiLlama
        """
        all_data = {
            'coingecko': {
                'market_data': self.get_coingecko_market_data(),
                'trending': self.get_coingecko_trending(),
                'ohlcv_24h': self.get_coingecko_ohlcv(days=1)
            },
            'news': self.get_rss_news(),
            'fear_greed': self.get_fear_greed_index(),
            'defi_llama': self.get_defi_llama_data()
        }

        logger.info("Aggregated market data from all sources")
        return all_data

    def format_for_llm_prompt(self) -> str:
        """
        Format market data as a human-readable string for LLM prompts.

        Returns:
            Formatted string with market data ready for LLM consumption
        """
        data = self.get_all_market_data()

        # Extract CoinGecko data
        cg_market = data.get('coingecko', {}).get('market_data', {})
        cg_trending = data.get('coingecko', {}).get('trending', [])
        news_items = data.get('news', [])

        # Format the output
        output_lines = ["=== MARKET DATA (CoinGecko) ==="]

        # Price and changes
        price = cg_market.get('price_usd')
        if price:
            output_lines.append(f"ETH Price: ${price:,.2f}")
        else:
            output_lines.append("ETH Price: N/A")

        # 24h change
        change_24h = cg_market.get('price_change_24h_percent')
        if change_24h is not None:
            sign = "+" if change_24h > 0 else ""
            output_lines.append(f"24h Change: {sign}{change_24h:.2f}%")
        else:
            output_lines.append("24h Change: N/A")

        # 7d change
        change_7d = cg_market.get('price_change_7d_percent')
        if change_7d is not None:
            sign = "+" if change_7d > 0 else ""
            output_lines.append(f"7d Change: {sign}{change_7d:.2f}%")
        else:
            output_lines.append("7d Change: N/A")

        # Volume
        volume = cg_market.get('total_volume_usd')
        if volume:
            output_lines.append(f"24h Volume: ${volume / 1e9:.1f}B")
        else:
            output_lines.append("24h Volume: N/A")

        # Market cap
        market_cap = cg_market.get('market_cap_usd')
        if market_cap:
            output_lines.append(f"Market Cap: ${market_cap / 1e9:.1f}B")
        else:
            output_lines.append("Market Cap: N/A")

        # 24h High/Low
        high_24h = cg_market.get('high_24h_usd')
        low_24h = cg_market.get('low_24h_usd')
        if high_24h and low_24h:
            output_lines.append(f"24h High/Low: ${high_24h:,.0f} / ${low_24h:,.0f}")
        else:
            output_lines.append("24h High/Low: N/A")

        # Trending coins
        if cg_trending:
            trending_names = [coin.get('name', 'Unknown') for coin in cg_trending[:7]]
            output_lines.append(f"Trending Coins: {', '.join(trending_names)}")
        else:
            output_lines.append("Trending Coins: N/A")

        output_lines.append("")  # Empty line

        # Add news section
        output_lines.append("=== RECENT CRYPTO NEWS ===")

        if news_items:
            now = datetime.now(timezone.utc)
            for item in news_items:
                title = item.get('title', 'No title')
                source = item.get('source', 'Unknown')
                published_str = item.get('published')

                # Calculate relative time
                time_ago = ""
                if published_str:
                    try:
                        published_dt = datetime.fromisoformat(published_str)
                        time_diff = now - published_dt
                        total_seconds = int(time_diff.total_seconds())

                        if total_seconds < 60:
                            time_ago = f"{total_seconds} sec ago"
                        elif total_seconds < 3600:
                            minutes = total_seconds // 60
                            time_ago = f"{minutes} min ago"
                        else:
                            hours = total_seconds // 3600
                            minutes = (total_seconds % 3600) // 60
                            if minutes > 0:
                                time_ago = f"{hours} hr {minutes} min ago"
                            else:
                                time_ago = f"{hours} hr ago"
                    except Exception as e:
                        logger.warning(f"Error calculating time ago: {e}")
                        time_ago = "recently"

                output_lines.append(f"- [{source}] {title} ({time_ago})")
        else:
            output_lines.append("No recent news in the last hour.")

        output_lines.append("")  # Empty line

        # Add Fear & Greed Index section
        output_lines.append("=== MARKET SENTIMENT ===")

        fear_greed = data.get('fear_greed')
        if fear_greed:
            current_value = fear_greed.get('value')
            current_label = fear_greed.get('label')
            history = fear_greed.get('history', [])

            output_lines.append(f"Fear & Greed Index: {current_value}/100 ({current_label})")

            # Build 7-day trend
            if history and len(history) > 0:
                # History is in descending order (newest first), reverse it for display
                history_reversed = list(reversed(history))
                values = [item.get('value', 0) for item in history_reversed]
                trend_str = " → ".join(str(v) for v in values)

                # Determine trend direction
                if len(values) >= 2:
                    first_val = values[0]
                    last_val = values[-1]

                    if last_val > first_val + 5:
                        trend_direction = "Rising"
                    elif last_val < first_val - 5:
                        trend_direction = "Falling"
                    else:
                        trend_direction = "Stable"
                else:
                    trend_direction = "Stable"

                output_lines.append(f"7-Day Trend: {trend_str} ({trend_direction})")
        else:
            output_lines.append("Fear & Greed: Unavailable")

        output_lines.append("")  # Empty line

        # Add DefiLlama on-chain metrics section
        output_lines.append("=== ON-CHAIN METRICS (DefiLlama) ===")

        defi_llama = data.get('defi_llama', {})
        if defi_llama:
            base_tvl = defi_llama.get('base_tvl')
            base_tvl_change = defi_llama.get('base_tvl_change_24h')
            base_stablecoin = defi_llama.get('base_stablecoin_mcap')
            base_dex_volume = defi_llama.get('base_dex_volume_24h')

            # Format TVL with change
            tvl_str = self._format_large_number(base_tvl)
            if base_tvl_change is not None:
                sign = "+" if base_tvl_change >= 0 else ""
                tvl_str += f" ({sign}{base_tvl_change:.1f}% 24h)"
            output_lines.append(f"Base Chain TVL: {tvl_str}")

            # Format stablecoin market cap
            stablecoin_str = self._format_large_number(base_stablecoin)
            output_lines.append(f"Stablecoins on Base: {stablecoin_str}")

            # Format DEX volume
            dex_volume_str = self._format_large_number(base_dex_volume)
            output_lines.append(f"Base DEX Volume (24h): {dex_volume_str}")
        else:
            output_lines.append("On-chain metrics: Unavailable")

        output_lines.append("")  # Empty line at the end

        return "\n".join(output_lines)


if __name__ == "__main__":
    # Example usage
    fetcher = MarketDataFetcher()

    print("Testing MarketDataFetcher...\n")

    # Test market data
    print("1. Fetching market data...")
    market_data = fetcher.get_coingecko_market_data()
    print(f"   ETH Price: ${market_data.get('price_usd', 'N/A')}")
    print()

    # Test trending
    print("2. Fetching trending coins...")
    trending = fetcher.get_coingecko_trending()
    print(f"   Found {len(trending)} trending coins")
    print()

    # Test formatted output
    print("3. Formatted output for LLM:")
    print(fetcher.format_for_llm_prompt())

    # Test caching (should be instant)
    print("4. Testing cache (should be instant)...")
    start = time.time()
    fetcher.format_for_llm_prompt()
    elapsed = time.time() - start
    print(f"   Cached call took {elapsed:.3f}s")

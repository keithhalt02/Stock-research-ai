
import streamlit as st
import yfinance as yf
import pandas as pd
from urllib.parse import quote_plus

st.set_page_config(
    page_title="Stock Research AI",
    page_icon="📈",
    layout="wide"
)

st.title("📈 Stock Research Analyst")
st.caption("Discover companies. Investigate fundamentals. Find overlooked opportunities.")

# Sidebar
st.sidebar.title("Research Desk")
page = st.sidebar.radio(
    "Navigate",
    ["Stock Research", "Watchlist", "Trend Discovery"]
)

if "watchlist" not in st.session_state:
    st.session_state.watchlist = []

def money(value):
    if value is None:
        return "N/A"
    try:
        if pd.isna(value):
            return "N/A"
        if abs(value) >= 1e12:
            return f"${value/1e12:.2f}T"
        if abs(value) >= 1e9:
            return f"${value/1e9:.2f}B"
        if abs(value) >= 1e6:
            return f"${value/1e6:.2f}M"
        return f"${value:,.2f}"
    except (TypeError, ValueError):
        return "N/A"

def percentage(value):
    try:
        if value is None or pd.isna(value):
            return "N/A"
        return f"{value * 100:.2f}%"
    except (TypeError, ValueError):
        return "N/A"

# STOCK RESEARCH
if page == "Stock Research":
    st.header("Company Research")

    ticker_input = st.text_input(
        "Enter a stock ticker",
        value="LB",
        placeholder="Example: LB, NVDA, PLTR"
    ).strip().upper()

    if st.button("Research Company", type="primary"):
        st.session_state.research_ticker = ticker_input

    ticker_symbol = st.session_state.get(
        "research_ticker", ticker_input
    )

    if ticker_symbol:
        try:
            stock = yf.Ticker(ticker_symbol)
            info = stock.info

            if not info or not info.get("longName"):
                st.error("Company information unavailable. Check the ticker.")
            else:
                st.subheader(
                    f"{info.get('longName', ticker_symbol)} ({ticker_symbol})"
                )
                st.write(info.get("longBusinessSummary", "No company description available."))

                price = info.get("currentPrice") or info.get("regularMarketPrice")
                previous = info.get("regularMarketPreviousClose")

                c1, c2, c3, c4 = st.columns(4)
                c1.metric("Share Price", money(price))
                c2.metric("Market Cap", money(info.get("marketCap")))
                c3.metric("Revenue", money(info.get("totalRevenue")))
                c4.metric("Free Cash Flow", money(info.get("freeCashflow")))

                st.divider()
                st.subheader("Financial Health")

                a, b, c = st.columns(3)
                a.metric("Gross Margin", percentage(info.get("grossMargins")))
                b.metric("Operating Margin", percentage(info.get("operatingMargins")))
                c.metric("Profit Margin", percentage(info.get("profitMargins")))

                d, e, f = st.columns(3)
                d.metric("Revenue Growth", percentage(info.get("revenueGrowth")))
                e.metric("Debt to Equity", str(info.get("debtToEquity", "N/A")))
                f.metric("Return on Equity", percentage(info.get("returnOnEquity")))

                st.divider()
                st.subheader("Historical Stock Performance")

                period = st.selectbox(
                    "Chart period",
                    ["6mo", "1y", "2y", "5y", "10y"],
                    index=2
                )

                history = stock.history(period=period)

                if not history.empty:
                    st.line_chart(history["Close"])
                    st.caption("Historical closing prices. Past performance does not predict future returns.")

                st.divider()
                st.subheader("Company Financial Statements")

                tab1, tab2, tab3 = st.tabs(
                    ["Income Statement", "Balance Sheet", "Cash Flow"]
                )

                with tab1:
                    st.dataframe(stock.financials, use_container_width=True)

                with tab2:
                    st.dataframe(stock.balance_sheet, use_container_width=True)

                with tab3:
                    st.dataframe(stock.cashflow, use_container_width=True)

                st.divider()
                st.subheader("Primary Research Sources")

                st.markdown(
                    f"[SEC Company Filings](https://www.sec.gov/edgar/search/#/q={quote_plus(ticker_symbol)})"
                )
                st.markdown(
                    f"[Company Investor Relations Search](https://www.google.com/search?q={quote_plus(ticker_symbol + ' investor relations earnings')})"
                )

                if st.button("⭐ Add to Watchlist"):
                    if ticker_symbol not in st.session_state.watchlist:
                        st.session_state.watchlist.append(ticker_symbol)
                        st.success("Added to watchlist!")

        except Exception as error:
            st.error(f"Unable to retrieve company data: {error}")
            st.info("Try again later or verify the ticker symbol.")

# WATCHLIST
elif page == "Watchlist":
    st.header("⭐ My Stock Watchlist")

    if not st.session_state.watchlist:
        st.info("Your watchlist is empty. Research a company and add it.")
    else:
        for symbol in st.session_state.watchlist:
            try:
                stock = yf.Ticker(symbol)
                info = stock.info
                price = info.get("currentPrice") or info.get("regularMarketPrice")
                st.write(
                    f"**{symbol}** — {info.get('longName', symbol)} — {money(price)}"
                )
                if st.button(f"Remove {symbol}", key=f"remove_{symbol}"):
                    st.session_state.watchlist.remove(symbol)
                    st.rerun()
            except Exception:
                st.write(symbol)

    st.caption("This first version stores your watchlist in the current browser session.")

# TREND DISCOVERY
elif page == "Trend Discovery":
    st.header("🔎 Emerging Trend Research")
    st.write(
        "Investigate products, consumer demand, and conversations "
        "that could point toward publicly traded companies."
    )

    search_term = st.text_input(
        "Enter a product, trend, or industry",
        placeholder="Example: home generators, AI data centers, GLP-1"
    )

    if search_term:
        query = quote_plus(search_term)

        st.subheader("Research Across Public Sources")

        st.markdown(
            f"[Google Trends — Search Interest](https://trends.google.com/trends/explore?q={query})"
        )
        st.markdown(
            f"[Reddit — Consumer Discussions](https://www.reddit.com/search/?q={query})"
        )
        st.markdown(
            f"[TikTok — Public Search](https://www.tiktok.com/search?q={query})"
        )
        st.markdown(
            f"[YouTube — Videos and Discussions](https://www.youtube.com/results?search_query={query})"
        )
        st.markdown(
            f"[Google News — Industry Developments](https://news.google.com/search?q={query})"
        )

        st.info(
            "These links open public research sources. "
            "This version does not yet automatically collect or analyze their posts."
        )

st.divider()
st.caption(
    "Research tool only. Financial data may be delayed, incomplete, "
    "or unavailable. Verify important figures against company filings. "
    "Not investment advice."
)

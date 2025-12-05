import streamlit as st
import pandas as pd
import plotly.express as px
import io
import sys
import os
from data_ingestion.data_loader import get_stock_data
import yfinance as yf
from valuation.lbo import lbo_model
from valuation.dcf_and_reporting import pipeline_value_report
from ta.momentum import RSIIndicator
from ta.trend import MACD
from ta.trend import SMAIndicator

# --- Project root path configuration ---
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

# --- Streamlit configuration ---
st.set_page_config(page_title="Equity Valuation App", layout="wide")
st.title("📊 Equity Valuation Tool")

# --- User inputs ---
ticker = st.text_input("Ticker (ex: AAPL, MSFT, TSLA)", "AAPL")
years = st.slider("Projection horizon (years)", 3, 10, 5)
revenue_growth = st.slider("Revenue growth (%)", -0.10, 0.20, 0.05, step=0.01, format="%.2f")


# ============================================================
# === MAIN PIPELINE ==========================================
# ============================================================


# ============================================================
# === SESSION RESTORATION / DCF DATA =========================
# ============================================================

# If a valuation was already computed, keep it in memory
if "res" in st.session_state:
    res = st.session_state["res"]
    dcf = res["dcf_res"]
    df_proj = res["df_proj"]
else:
    res, dcf, df_proj = None, None, None

# ============================================================
# === RUN NEW VALUATION ======================================
# ============================================================

if st.button("Run Valuation"):
    res = pipeline_value_report(ticker, years=years, revenue_growth=revenue_growth)
    st.session_state["res"] = res
    st.session_state["ticker"] = ticker
    dcf = res["dcf_res"]
    df_proj = res["df_proj"]

# Stop execution if no valuation data yet
if res is None:
    st.info("👉 Run the DCF valuation first to enable LBO simulations.")
    st.stop()

# ============================================================
# === DCF SUMMARY =============================================
# ============================================================
st.subheader("Valuation Summary")
st.metric("Enterprise Value", f"${dcf['enterprise_value']:,.0f}")
st.metric("Equity Value", f"${dcf['equity_value']:,.0f}")

try:
    stock_data = get_stock_data(ticker, period="1d")
    stock = yf.Ticker(ticker)
    market_cap = stock.info.get("marketCap", None)
    if market_cap:
        diff_pct = (dcf["equity_value"] - market_cap) / market_cap * 100
        st.metric("📈 Market Cap (Yahoo)", f"${market_cap:,.0f}", f"{diff_pct:+.1f}% vs DCF Equity Value")
        ratio = min(dcf["equity_value"] / market_cap, 2)
        st.progress(min(ratio / 2, 1.0))
        st.caption(f"DCF value represents {ratio * 100:.1f}% of current market price")
except Exception as e:
    st.error(f"Error retrieving market price: {e}")

if dcf["per_share"]:
    st.metric("Value per Share", f"${dcf['per_share']:.2f}")

# --- FCF graph ---
fig = px.line(df_proj, x="year", y="fcf", title="Projected Free Cash Flows")
st.plotly_chart(fig, use_container_width=True)

st.subheader("Sensitivity (WACC vs g)")
sensi = res["sensitivity"]

fig_sensi = px.imshow(
    sensi.values,
    x=sensi.columns,
    y=sensi.index,
    color_continuous_scale="RdBu",
    labels=dict(x="Terminal growth", y="WACC", color="EV"),
    title="Sensitivity Heatmap"
)
st.plotly_chart(fig_sensi, use_container_width=True)

# ============================================================
# === 📊 EARNINGS VOLATILITY TRACKER =========================
# ============================================================

st.subheader("📊 Earnings Volatility Tracker")

try:
    stock = yf.Ticker(ticker)
    earnings_dates = stock.earnings_dates
    hist = stock.history(period="3y")
    vol_moves = []

    for d in earnings_dates.index:
        date = pd.to_datetime(d)

        # Vérifie qu'il y a bien des cours avant et après
        before_data = hist.loc[:date - pd.Timedelta(days=3)]
        after_data = hist.loc[date + pd.Timedelta(days=3):]

        if before_data.empty or after_data.empty:
            continue  # saute cette date s'il n'y a pas assez de données

        before = before_data["Close"].iloc[-1]
        after = after_data["Close"].iloc[0]
        move = (after - before) / before * 100
        vol_moves.append(move)

    if len(vol_moves) == 0:
        st.warning("⚠️ Not enough earnings data available to compute volatility.")
    else:
        avg_move = abs(pd.Series(vol_moves)).mean()

        # Déterminer un niveau de spéculation
        if avg_move < 3:
            risk = "🟢 Stable"
        elif avg_move < 8:
            risk = "🟡 Moderate"
        else:
            risk = "🔴 Speculative"

        st.metric("Average Post-Earnings Move", f"{avg_move:.1f}%")
        st.markdown(f"**Speculation Level:** {risk}")

        # Graphique
        valid_dates = earnings_dates.index[:len(vol_moves)]
        fig_vol = px.bar(
            x=valid_dates,
            y=vol_moves,
            title="Stock Reaction After Earnings (%)",
            labels={"x": "Earnings Date", "y": "3-Day Move (%)"},
            color=vol_moves,
            color_continuous_scale="RdBu"
        )
        st.plotly_chart(fig_vol, use_container_width=True)

        # Commentaire automatique
        if avg_move > 8:
            st.info(
                "💬 The stock shows strong speculative sensitivity — price reactions exceed ±8% around earnings releases.")
        elif avg_move > 3:
            st.info("💬 The stock shows moderate volatility around earnings announcements.")
        else:
            st.info(
                "💬 The stock appears stable around earnings dates, suggesting more predictable pricing behavior.")

except Exception as e:
    st.warning(f"⚠️ Earnings Volatility Tracker unavailable: {e}")

# ============================================================
# === 📈 MARKET MOMENTUM INSIGHT =============================
# ============================================================

st.subheader("📈 Market Momentum Insight")

try:
    import numpy as np
    from ta.momentum import RSIIndicator
    from ta.trend import SMAIndicator

    # --- Data download ---
    stock = yf.Ticker(ticker)
    hist = stock.history(period="6mo")
    sp500 = yf.Ticker("^GSPC").history(period="6mo")

    if hist.empty or sp500.empty:
        st.warning("⚠️ Not enough market data available for momentum analysis.")
    else:
        # --- Compute moving averages ---
        hist["MA20"] = hist["Close"].rolling(window=20).mean()
        hist["MA50"] = hist["Close"].rolling(window=50).mean()

        # --- RSI (Relative Strength Index) ---
        hist["RSI"] = RSIIndicator(close=hist["Close"], window=14).rsi()

        # --- Relative Performance vs S&P500 ---
        rel_perf = (hist["Close"].pct_change(1).add(1).cumprod().iloc[-1] /
                    sp500["Close"].pct_change(1).add(1).cumprod().iloc[-1] - 1) * 100

        # --- Plot price with MAs ---
        fig_price = px.line(hist, x=hist.index, y=["Close", "MA20", "MA50"],
                            title="Price & Moving Averages (6 months)",
                            labels={"value": "Price ($)", "variable": "Series"})
        st.plotly_chart(fig_price, use_container_width=True)

        # --- RSI Plot ---
        fig_rsi = px.line(hist, x=hist.index, y="RSI", title="Relative Strength Index (RSI)")
        fig_rsi.add_hline(y=70, line_dash="dot", line_color="red")
        fig_rsi.add_hline(y=30, line_dash="dot", line_color="green")
        st.plotly_chart(fig_rsi, use_container_width=True)

        # --- Metrics ---
        latest_close = hist["Close"].iloc[-1]
        ma50 = hist["MA50"].iloc[-1]
        deviation = (latest_close - ma50) / ma50 * 100 if ma50 else 0
        rsi_value = hist["RSI"].iloc[-1]

        col1, col2, col3 = st.columns(3)
        col1.metric("Current Price", f"${latest_close:,.2f}")
        col2.metric("Distance from 50d MA", f"{deviation:+.1f}%")
        col3.metric("RSI (14d)", f"{rsi_value:.1f}")

        st.metric("Outperformance vs S&P500 (6mo)", f"{rel_perf:.1f}%")

        # --- Interpretation ---
        commentary = "💬 "

        # Momentum trend
        if deviation > 10:
            commentary += "The stock trades significantly above its medium-term trend (bullish momentum). "
        elif deviation < -10:
            commentary += "The stock trades well below its medium-term trend (bearish pressure). "
        else:
            commentary += "The stock trades near its medium-term average, suggesting balanced momentum. "

        # RSI
        if rsi_value > 70:
            commentary += "RSI indicates overbought conditions — short-term correction possible. "
        elif rsi_value < 30:
            commentary += "RSI indicates oversold territory — potential rebound zone. "
        else:
            commentary += "RSI remains in neutral range. "

        # Relative performance
        if rel_perf > 10:
            commentary += f"Outperformed the S&P500 by {rel_perf:.1f}% over 6 months — strong relative strength."
        elif rel_perf < -5:
            commentary += f"Underperformed the S&P500 by {abs(rel_perf):.1f}% — relative weakness."
        else:
            commentary += "Performance aligned with the broader market."

        st.info(commentary)

except Exception as e:
    st.warning(f"⚠️ Market Momentum Insight unavailable: {e}")


# ============================================================
# === 💼 INTERACTIVE LBO (STABLE) =============================
# ============================================================

st.subheader("💼 Interactive LBO Simulator")
st.markdown("Adjust the parameters below to simulate different buyout scenarios:")

if "lbo_res" not in st.session_state:
    st.session_state["lbo_res"] = None

# --- User inputs ---
lbo_type = st.selectbox("LBO Type", ["Aggressive (70% debt)", "Balanced (50% debt)", "Conservative (30% debt)"])
debt_ratio = 0.7 if "Aggressive" in lbo_type else 0.5 if "Balanced" in lbo_type else 0.3
equity_ratio = 1 - debt_ratio

equity_contrib = st.slider("Equity Contribution (%)", 10, 60, int(equity_ratio * 100), step=5, key="equity_contrib")
exit_multiple = st.slider("Exit EV / EBITDA Multiple", 6.0, 14.0, 10.0, 0.5, key="exit_mult")
interest_rate = st.slider("Debt Interest Rate (%)", 2.0, 12.0, 6.0, 0.5, key="int_rate") / 100

if st.button("Run Interactive LBO"):
    try:
        purchase_price = df_proj["fcf"].sum()
        total_equity = purchase_price * (equity_contrib / 100)
        total_debt = purchase_price - total_equity

        res_lbo = lbo_model(
            df_proj=df_proj,
            purchase_price=purchase_price,
            equity_contrib=total_equity,
            debt_contrib=total_debt,
            interest_rate=interest_rate,
            exit_year=df_proj["year"].iloc[-1],
            exit_ev_multiple=exit_multiple
        )

        st.session_state["lbo_res"] = res_lbo
        st.session_state["params"] = {"total_equity": total_equity}

    except Exception as e:
        st.error(f"❌ LBO simulation error: {e}")

# --- Persistent LBO display ---
if st.session_state["lbo_res"]:
    lbo_res = st.session_state["lbo_res"]
    total_equity = st.session_state["params"]["total_equity"]

    st.success(f"✅ Active simulation — Exit EV: ${lbo_res['exit_ev']:,.0f}")
    st.metric("IRR", f"{lbo_res['IRR']*100:.1f}%")
    st.metric("MOIC", f"{lbo_res['MOIC']:.2f}x")

    df_lbo = pd.DataFrame(lbo_res["df_lbo"]) if isinstance(lbo_res["df_lbo"], pd.DataFrame) else pd.DataFrame()
    if not df_lbo.empty:
        fig_lbo = px.line(df_lbo, x="year", y=["debt_end", "equity_end"], title="Debt vs Equity Evolution")
        st.plotly_chart(fig_lbo, use_container_width=True)

        cashout = lbo_res["final_equity"] - total_equity
        fig_cash = px.bar(x=["Initial Equity", "Exit Equity"], y=[total_equity, lbo_res["final_equity"]],
                          text=[f"${total_equity:,.0f}", f"${lbo_res['final_equity']:,.0f}"],
                          title=f"Equity Cash-Out at Exit (Gain: ${cashout:,.0f})")
        st.plotly_chart(fig_cash, use_container_width=True)

    # ============================================================
    # === AUTOMATIC LBO + EXCEL EXPORT ==========================
    # ============================================================
    st.subheader("💼 LBO Quick Test (auto)")

    lbo_res = {}  # ✅ initialization for global usage

    try:
        purchase_price = df_proj["fcf"].sum()
        lbo_res = lbo_model(
            df_proj=df_proj,
            purchase_price=purchase_price,
            equity_contrib=purchase_price * 0.3,
            debt_contrib=purchase_price * 0.7,
            interest_rate=0.06,
            exit_year=df_proj["year"].iloc[-1],
            exit_ev_multiple=10.0
        )

        st.success("✅ LBO model ran successfully.")
        st.write(lbo_res)

        # --- Excel preparation ---
        df_lbo = pd.DataFrame([lbo_res])
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            df_proj.to_excel(writer, index=False, sheet_name="DCF_Projection")
            df_lbo.to_excel(writer, index=False, sheet_name="LBO_Result")
        output.seek(0)

        st.download_button(
            label="📥 Download LBO Results (Excel)",
            data=output,
            file_name=f"{ticker}_LBO_results.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

    except Exception as e:
        st.error(f"❌ LBO test failed: {e}")

    # ============================================================
    # === DCF vs LBO SYNTHESIS ==================================
    # ============================================================
    st.subheader("📈 DCF vs LBO — Synthesis")
    try:
        irr = lbo_res.get("IRR", None)
        moic = lbo_res.get("MOIC", None)
        exit_ev = lbo_res.get("exit_ev", None)
        final_equity = lbo_res.get("final_equity", None)

        dcf_ev = dcf["enterprise_value"]
        dcf_eq = dcf["equity_value"]

        # Compute relative difference between DCF and LBO exit values
        diff_ev = (exit_ev - dcf_ev) / dcf_ev * 100 if dcf_ev else None
        diff_eq = (final_equity - dcf_eq) / dcf_eq * 100 if dcf_eq else None

        # Compact display
        col1, col2, col3 = st.columns(3)
        col1.metric("Enterprise Value (DCF)", f"${dcf_ev:,.0f}")
        col2.metric("Exit EV (LBO)", f"${exit_ev:,.0f}", f"{diff_ev:+.1f}% vs DCF")
        col3.metric("IRR (LBO)", f"{irr*100:.1f}%" if irr else "—")

        col1.metric("Equity Value (DCF)", f"${dcf_eq:,.0f}")
        col2.metric("Equity Exit (LBO)", f"${final_equity:,.0f}", f"{diff_eq:+.1f}% vs DCF")
        col3.metric("MOIC (LBO)", f"{moic:.2f}x" if moic else "—")

        # --- Comparative bar chart ---
        synth_data = pd.DataFrame({
            "Metric": ["Enterprise Value", "Equity Value"],
            "DCF": [dcf_ev, dcf_eq],
            "LBO Exit": [exit_ev, final_equity]
        })
        fig_synth = px.bar(
            synth_data,
            x="Metric",
            y=["DCF", "LBO Exit"],
            barmode="group",
            text_auto=".2s",
            title="DCF vs LBO — Value Comparison",
            labels={"value": "Value ($)", "Metric": ""}
        )
        st.plotly_chart(fig_synth, use_container_width=True)

    except Exception as e:
        st.warning(f"⚠️ DCF vs LBO synthesis unavailable: {e}")

    # --- Automatic interpretation ---
    try:
        commentary = ""

        # Compare DCF vs Market
        if "market_cap" in locals() and market_cap:
            diff_market = (dcf_eq - market_cap) / market_cap * 100
            if abs(diff_market) < 5:
                commentary += f"💬 DCF valuation is close to market value ({diff_market:+.1f}%). "
            elif diff_market > 0:
                commentary += f"💬 DCF valuation is {diff_market:+.1f}% above the market, suggesting mild overvaluation. "
            else:
                commentary += f"💬 DCF valuation is {diff_market:+.1f}% below the market, indicating potential downside. "

        # Compare DCF vs LBO
        if diff_ev and diff_eq:
            if diff_ev > 0:
                commentary += f"LBO exit value is higher than DCF (+{diff_ev:.1f}% EV), "
            else:
                commentary += f"LBO exit value is lower than DCF ({diff_ev:.1f}% EV), "

            commentary += f"with an IRR of {irr * 100:.1f}% and MOIC of {moic:.2f}x."
        else:
            commentary += "Not enough data to interpret the consistency between both models."

        commentary = commentary.replace("higher", "💹 **higher**")
        commentary = commentary.replace("lower", "📉 **lower**")
        commentary = commentary.replace("IRR", "💰 **IRR**")
        st.markdown(f"### 🧠 Automatic Analysis\n{commentary}", unsafe_allow_html=True)

    except Exception as e:
        st.warning(f"Unable to generate automatic commentary: {e}")

    # ============================================================
    # === PROFESSIONAL PDF EXPORT ================================
    # ============================================================
    st.subheader("📄 Export Report")

    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image, Table, TableStyle
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

        buffer = io.BytesIO()
        pdf = SimpleDocTemplate(buffer, pagesize=A4,
                                rightMargin=40, leftMargin=40, topMargin=50, bottomMargin=30)

        styles = getSampleStyleSheet()
        styles.add(ParagraphStyle(name="CenterTitle", fontSize=16, alignment=1, spaceAfter=12))
        styles.add(ParagraphStyle(name="SectionTitle", fontSize=13, textColor=colors.HexColor("#0056B3"), spaceAfter=8))
        styles.add(ParagraphStyle(name="Body", fontSize=10, leading=14))

        story = []

        # --- Logo & Header ---
        logo_path = os.path.join(ROOT_DIR, "assets", "logo_equival.png")
        if os.path.exists(logo_path):
            story.append(Image(logo_path, width=100, height=40))
            story.append(Spacer(1, 12))

        story.append(Paragraph("📊 EQUITY VALUATION REPORT", styles["CenterTitle"]))
        story.append(Paragraph(f"<b>Ticker:</b> {ticker} &nbsp;&nbsp;&nbsp; <b>Horizon:</b> {years} years &nbsp;&nbsp;&nbsp; <b>Growth:</b> {revenue_growth*100:.1f}%", styles["Body"]))
        story.append(Spacer(1, 20))
        story.append(Paragraph("<b>Generated by Equival — Automated Financial Valuation</b>", styles["Body"]))
        story.append(Spacer(1, 20))

        # --- DCF section ---
        story.append(Paragraph("1️⃣ DCF Valuation Summary", styles["SectionTitle"]))
        dcf_data = [
            ["Enterprise Value", f"${dcf['enterprise_value']:,.0f}"],
            ["Equity Value", f"${dcf['equity_value']:,.0f}"],
            ["Value per Share", f"${dcf['per_share']:.2f}"]
        ]
        table_dcf = Table(dcf_data, colWidths=[200, 200])
        table_dcf.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAF1FB")),
            ("TEXTCOLOR", (0, 0), (-1, -1), colors.black),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.gray),
            ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
            ("FONTSIZE", (0, 0), (-1, -1), 10),
        ]))
        story.append(table_dcf)
        story.append(Spacer(1, 20))

        # --- LBO section ---
        story.append(Paragraph("2️⃣ LBO Summary", styles["SectionTitle"]))
        lbo_data = [
            ["Exit Enterprise Value", f"${lbo_res.get('exit_ev', 0):,.0f}"],
            ["Exit Equity Value", f"${lbo_res.get('final_equity', 0):,.0f}"],
            ["IRR", f"{lbo_res.get('IRR', 0)*100:.1f}%"],
            ["MOIC", f"{lbo_res.get('MOIC', 0):.2f}x"]
        ]
        table_lbo = Table(lbo_data, colWidths=[200, 200])
        table_lbo.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#FFF4E6")),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.gray),
        ]))
        story.append(table_lbo)
        story.append(Spacer(1, 20))

        # --- Comparative insights ---
        story.append(Paragraph("3️⃣ Comparative Insights", styles["SectionTitle"]))
        story.append(Paragraph(commentary, styles["Body"]))
        story.append(Spacer(1, 20))

        # --- Footer ---
        story.append(Paragraph("<hr width='100%' color='#999999'/>", styles["Body"]))
        story.append(Paragraph("Generated with Equival © 2025 — Automated valuation software by Swann CHARLERY-FONTES", styles["Body"]))

        pdf.build(story)
        buffer.seek(0)

        st.download_button(
            label="📥 Download Professional PDF Report",
            data=buffer,
            file_name=f"{ticker}_Valuation_Report_Equival.pdf",
            mime="application/pdf"
        )

    except Exception as e:
        st.warning(f"⚠️ PDF error: {e}")

    # --- Comparables ---
    # --- Improved comparables ---
    st.subheader("📊 Market Multiples Comparables")

    comps = res["comparables"]

    if not comps.empty:
        # Compute median multiples
        median_ev_ebitda = comps["EV/EBITDA"].median() if "EV/EBITDA" in comps else None
        median_pe = comps["P/E"].median() if "P/E" in comps else None
        median_ev_sales = comps["EV/Revenue"].median() if "EV/Revenue" in comps else None

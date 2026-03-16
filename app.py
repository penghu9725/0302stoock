import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import time
# ================= 网页基础设置 =================
st.set_page_config(page_title="A股全市场量化筛选器", layout="wide")
st.title("📈 A股首阳倍量全市场扫描 (四维共振版)")
st.markdown("使用雅虎财经多线程接口。已加入均线判断，拉取3个月数据，全市场扫描约需2-4分钟。")

# ================= 左侧控制面板 =================
st.sidebar.header("⚙️ 筛选参数设置")

# 👇 新增：涨幅区间滑块
min_pct, max_pct = st.sidebar.slider("今日涨幅区间 (%)", min_value=-10.0, max_value=20.0, value=(2.0, 5.0), step=0.5)
vol_multiplier = st.sidebar.slider("成交量放大倍数 (倍量)", min_value=1.5, max_value=4.0, value=2.0, step=0.1)

st.sidebar.markdown("---")
st.sidebar.markdown("**市值与换手率过滤** (需配合下方CSV发挥作用，倍量+换手率限制是识别主力资金的平替方案)")
min_mv, max_mv = st.sidebar.slider("流通市值区间 (亿元)", min_value=0, max_value=1000, value=(50, 200), step=10)
min_turnover, max_turnover = st.sidebar.slider("换手率区间 (%)", min_value=0.0, max_value=30.0, value=(5.0, 10.0), step=0.5)

st.sidebar.markdown("---")
st.sidebar.markdown("**数据源设置**")
# 允许用户上传全市场代码表
uploaded_file = st.sidebar.file_uploader("上传 CSV 代码表 (需包含 'Symbol'列，可选 'MarketCap'和'Turnover'列)", type=['csv'])


# ================= 核心多线程筛选逻辑 =================
# 👇 修改：将 pct_min, pct_max 传入缓存函数，确保拖动涨幅滑块时能动态重新计算
@st.cache_data(ttl=3600, show_spinner=False)
def fetch_and_filter_all(tickers_list, vol_mult, pct_min, pct_max):
    results = []

    # 将大列表分块（每块 500 只），避免单次请求过大导致雅虎拒绝服务
    chunk_size = 150
    chunks = [tickers_list[i:i + chunk_size] for i in range(0, len(tickers_list), chunk_size)]

    progress_bar = st.progress(0)
    status_text = st.empty()

    for i, chunk in enumerate(chunks):
        status_text.text(f"正在多线程下载数据并计算均线: 第 {i + 1}/{len(chunks)} 批次...")

        # 👇 修改：为了计算 30 日均线，必须将 "2d" 改为 "3mo" (拉取3个月的数据)
        data = yf.download(chunk, period="3mo", group_by="ticker", threads=True)

        # 解析返回的多层级 DataFrame
        for ticker in chunk:
            try:
                # 如果只有单只股票，yf.download 返回结构不同，这里做兼容处理
                if len(chunk) == 1:
                    df = data
                else:
                    df = data[ticker]

                # 确保没有严重缺失值，并且数据量足够计算 30 日均线
                df = df.dropna(subset=['Close', 'Volume'])
                if df.empty or len(df) < 32:
                    continue

                # 👇 新增：计算 5日 和 30日 移动平均线
                df['MA5'] = df['Close'].rolling(window=5).mean()
                df['MA30'] = df['Close'].rolling(window=30).mean()

                yesterday = df.iloc[-2]
                today = df.iloc[-1]

                # 防止因为昨日停牌量为0导致的除零报错
                if yesterday['Volume'] <= 0:
                    continue

                # 1. 基础形态判断 (首阳、倍量、非一字)
                was_yin = yesterday['Close'] < yesterday['Open']
                is_yang = today['Close'] > today['Open']
                is_beiliang = today['Volume'] >= (yesterday['Volume'] * vol_mult)
                not_yizi = today['High'] > today['Low']

                # 👇 新增 2：计算今日涨幅，并判断是否在设定区间 (2%-5%)
                pct_change = (today['Close'] - yesterday['Close']) / yesterday['Close'] * 100
                is_target_pct = (pct_min <= pct_change <= pct_max)

                # 👇 新增 3：均线核心逻辑判断
                is_ma5_over_ma30 = today['MA5'] > today['MA30']      # 5日线金叉30日线 (5日线在上方)
                is_ma5_trend_up = today['MA5'] > yesterday['MA5']    # 5日线趋势向上
                is_above_ma = (today['Close'] > today['MA5']) and (today['Close'] > today['MA30']) # 股价均线之上

                # 综合大满足！只有同时满足所有条件，才加入结果列表
                if was_yin and is_yang and is_beiliang and not_yizi and is_target_pct and is_ma5_over_ma30 and is_ma5_trend_up and is_above_ma:
                    results.append({
                        "股票代码": ticker,
                        "最新价": round(today['Close'], 2),
                        "今日涨幅(%)": round(pct_change, 2),   # 新增
                        "5日线": round(today['MA5'], 2),       # 新增
                        "30日线": round(today['MA30'], 2),      # 新增
                        "今日成交量": int(today['Volume']),
                        "量比(估算)": round(today['Volume'] / yesterday['Volume'], 2)
                    })
            except Exception:
                pass  # 忽略无数据或异常的股票

        progress_bar.progress((i + 1) / len(chunks))
        time.sleep(2)
    progress_bar.empty()
    status_text.empty()
    return pd.DataFrame(results)


# ================= 按钮与结果展示 =================
if st.button("🚀 开始极速全市场扫描", type="primary"):

    df_symbols = pd.DataFrame()  # 初始化为空

    # 获取股票池
    if uploaded_file is not None:
        try:
            df_symbols = pd.read_csv(uploaded_file)
            tickers_list = df_symbols['Symbol'].dropna().astype(str).tolist()
            st.info(f"成功读取本地代码库，共 {len(tickers_list)} 只股票。")
        except Exception as e:
            st.error(f"读取 CSV 失败，请检查文件格式。错误: {e}")
            tickers_list = []
    else:
        st.warning("未上传全市场 CSV，正在使用默认测试股票池（7只股票）...")
        tickers_list = ["600000.SS", "600036.SS", "000001.SZ", "000858.SZ", "600519.SS", "002594.SZ", "601318.SS"]

    if tickers_list:
        with st.spinner("正在进行多线程并发计算，这需要拉取3个月数据，请耐心等待..."):
            # 👇 修改：传入涨幅滑块参数
            final_df = fetch_and_filter_all(tickers_list, vol_multiplier, min_pct, max_pct)

        if not final_df.empty:

            # CSV 基础信息合并和市值/换手率过滤
            if not df_symbols.empty:
                col_rename_map = {}
                for col in df_symbols.columns:
                    if col.lower() in ['marketcap', '市值', '流通市值']:
                        col_rename_map[col] = '市值(亿元)'
                    elif col.lower() in ['turnover', '换手率']:
                        col_rename_map[col] = '换手率(%)'
                    elif col.lower() in ['name', '名称', '股票名称']:
                        col_rename_map[col] = '股票名称'

                df_symbols_renamed = df_symbols.rename(columns=col_rename_map)
                df_symbols_renamed = df_symbols_renamed.rename(columns={'Symbol': '股票代码'})

                cols_to_merge = ['股票代码'] + [c for c in ['股票名称', '市值(亿元)', '换手率(%)'] if c in df_symbols_renamed.columns]
                final_df = pd.merge(final_df, df_symbols_renamed[cols_to_merge], on='股票代码', how='left')

                if '市值(亿元)' in final_df.columns:
                    final_df = final_df[(final_df['市值(亿元)'].isna()) | (
                                (final_df['市值(亿元)'] >= min_mv) & (final_df['市值(亿元)'] <= max_mv))]
                if '换手率(%)' in final_df.columns:
                    final_df = final_df[(final_df['换手率(%)'].isna()) | (
                                (final_df['换手率(%)'] >= min_turnover) & (final_df['换手率(%)'] <= max_turnover))]

            # 👇 新增：按涨幅排名 (降序)
            if '今日涨幅(%)' in final_df.columns:
                final_df = final_df.sort_values(by='今日涨幅(%)', ascending=False).reset_index(drop=True)

            st.success(f"扫描完成！经过层层严苛筛选，共选出 {len(final_df)} 只超级强势标的。")

            # 调整展示列的顺序，把股票名称放前面
            if '股票名称' in final_df.columns:
                cols = ['股票代码', '股票名称'] + [c for c in final_df.columns if c not in ['股票代码', '股票名称']]
                final_df = final_df[cols]

            st.dataframe(final_df, use_container_width=True)
        else:
            st.warning("非常遗憾，当前行情下没有同时满足这四大严苛条件的标的。")

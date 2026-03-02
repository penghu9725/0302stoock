import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np

# ================= 网页基础设置 =================
st.set_page_config(page_title="A股全市场量化筛选器", layout="wide")
st.title("📈 A股首阳倍量全市场扫描 (极速版)")
st.markdown("使用雅虎财经多线程接口，支持一键扫描 5000+ 只股票。")

# ================= 左侧控制面板 =================
st.sidebar.header("⚙️ 筛选参数设置")
vol_multiplier = st.sidebar.slider("成交量放大倍数 (倍量)", min_value=1.5, max_value=4.0, value=2.0, step=0.1)
min_mv, max_mv = st.sidebar.slider("流通市值区间 (亿元)", min_value=0, max_value=1000, value=(50, 200), step=10)
min_turnover, max_turnover = st.sidebar.slider("换手率区间 (%)", min_value=0.0, max_value=30.0, value=(5.0, 10.0),
                                               step=0.5)

st.sidebar.markdown("---")
st.sidebar.markdown("**数据源设置**")
# 允许用户上传全市场代码表
uploaded_file = st.sidebar.file_uploader("上传 CSV 代码表 (需包含 'Symbol'列，可选 'MarketCap'和'Turnover'列)",
                                         type=['csv'])


# ================= 核心多线程筛选逻辑 =================
# 修复1：将 vol_multiplier 传入缓存函数，确保拖动滑块时能动态重新计算
@st.cache_data(ttl=3600, show_spinner=False)
def fetch_and_filter_all(tickers_list, vol_mult):
    results = []

    # 将大列表分块（每块 500 只），避免单次请求过大导致雅虎拒绝服务
    chunk_size = 500
    chunks = [tickers_list[i:i + chunk_size] for i in range(0, len(tickers_list), chunk_size)]

    progress_bar = st.progress(0)
    status_text = st.empty()

    for i, chunk in enumerate(chunks):
        status_text.text(f"正在多线程下载数据: 第 {i + 1}/{len(chunks)} 批次...")

        # 批量下载最近 2 天的数据 (极速模式)
        data = yf.download(chunk, period="2d", group_by="ticker", threads=True)

        # 解析返回的多层级 DataFrame
        for ticker in chunk:
            try:
                # 如果只有单只股票，yf.download 返回结构不同，这里做兼容处理
                if len(chunk) == 1:
                    df = data
                else:
                    df = data[ticker]

                # 确保有两天的数据，并且没有严重缺失值
                if df.empty or len(df) < 2 or pd.isna(df['Close'].iloc[-1]) or pd.isna(df['Volume'].iloc[-2]):
                    continue

                yesterday = df.iloc[-2]
                today = df.iloc[-1]

                # 修复2：防止因为昨日停牌量为0导致的除零报错
                if yesterday['Volume'] <= 0:
                    continue

                # 形态判断
                was_yin = yesterday['Close'] < yesterday['Open']
                is_yang = today['Close'] > today['Open']
                is_beiliang = today['Volume'] >= (yesterday['Volume'] * vol_mult)
                not_yizi = today['High'] > today['Low']

                if was_yin and is_yang and is_beiliang and not_yizi:
                    results.append({
                        "股票代码": ticker,
                        "最新价": round(today['Close'], 2),
                        "今日成交量": int(today['Volume']),
                        "量比(估算)": round(today['Volume'] / yesterday['Volume'], 2)
                    })
            except Exception:
                pass  # 忽略无数据或异常的股票

        progress_bar.progress((i + 1) / len(chunks))

    progress_bar.empty()
    status_text.empty()
    return pd.DataFrame(results)


# ================= 按钮与结果展示 =================
if st.button("🚀 开始全市场扫描", type="primary"):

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
        with st.spinner("正在进行多线程并发计算，请耐心等待（全市场约需1-3分钟）..."):
            # 传入当前的倍量滑块参数
            final_df = fetch_and_filter_all(tickers_list, vol_multiplier)

        if not final_df.empty:

            # 修复3：如果上传的 CSV 中包含了基础信息，在这里进行合并和市值/换手率过滤
            if not df_symbols.empty:
                # 智能识别可能出现的中文或英文列名
                col_rename_map = {}
                for col in df_symbols.columns:
                    if col.lower() in ['marketcap', '市值', '流通市值']:
                        col_rename_map[col] = '市值(亿元)'
                    elif col.lower() in ['turnover', '换手率']:
                        col_rename_map[col] = '换手率(%)'
                    elif col.lower() in ['name', '名称', '股票名称']:
                        col_rename_map[col] = '股票名称'

                # 重命名并合并
                df_symbols_renamed = df_symbols.rename(columns=col_rename_map)
                df_symbols_renamed = df_symbols_renamed.rename(columns={'Symbol': '股票代码'})

                # 保留需要的列去合并 (过滤掉不需要的杂乱列)
                cols_to_merge = ['股票代码'] + [c for c in ['股票名称', '市值(亿元)', '换手率(%)'] if
                                                c in df_symbols_renamed.columns]
                final_df = pd.merge(final_df, df_symbols_renamed[cols_to_merge], on='股票代码', how='left')

                # 运用滑块进行过滤（前提是 CSV 里提供了该数据）
                if '市值(亿元)' in final_df.columns:
                    final_df = final_df[(final_df['市值(亿元)'].isna()) | (
                                (final_df['市值(亿元)'] >= min_mv) & (final_df['市值(亿元)'] <= max_mv))]
                if '换手率(%)' in final_df.columns:
                    final_df = final_df[(final_df['换手率(%)'].isna()) | (
                                (final_df['换手率(%)'] >= min_turnover) & (final_df['换手率(%)'] <= max_turnover))]

            st.success(f"扫描完成！共筛选出 {len(final_df)} 只符合所有条件的标的。")

            # 调整展示列的顺序，把股票名称放前面
            if '股票名称' in final_df.columns:
                cols = ['股票代码', '股票名称'] + [c for c in final_df.columns if c not in ['股票代码', '股票名称']]
                final_df = final_df[cols]

            st.dataframe(final_df, use_container_width=True)
        else:
            st.warning("当前股票池中没有符合条件的股票。")
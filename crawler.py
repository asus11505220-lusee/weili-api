import os
import sys
import csv
import time
import datetime
import requests

FILE_539   = '今彩539_歷史資料.csv'
FILE_WEILI = '威力彩_歷史資料.csv'
FILE_LOTTO = '大樂透_歷史資料.csv'

API_539   = "https://api.taiwanlottery.com/TLCAPIWeB/Lottery/Daily539Result"
API_WEILI = "https://api.taiwanlottery.com/TLCAPIWeB/Lottery/SuperLotto638Result"
API_LOTTO = "https://api.taiwanlottery.com/TLCAPIWeB/Lottery/Lotto649Result"

# 透過 Google Cloud 台灣機房 (asia-east1) 中繼抓取，繞過 GitHub 海外 IP 403 封鎖
PROXY_URL     = "https://weili-api-1044661312263.asia-east1.run.app/api/v1/tl_proxy"
PROXY_API_KEY = "Fortune2026-SuperKey"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.taiwanlottery.com/",
}

MAX_LOOKAHEAD = 20


def get_taipei_roc_year():
    """取得台北時間的當前民國年（西元年 - 1911）"""
    tz = datetime.timezone(datetime.timedelta(hours=8))
    return datetime.datetime.now(tz).year - 1911


def get_next_issue(last_issue):
    """
    計算下一期的起始期號，正確處理跨年換期問題。
    台灣彩券期號格式：民國年(3碼) + 當年度期數(6碼)
    每年 1/1 起重置為 {roc_year}000001
    """
    current_roc_year = get_taipei_roc_year()
    if last_issue == 0:
        return current_roc_year * 1000000 + 1

    last_year = last_issue // 1000000  # 取前3碼（民國年）
    if current_roc_year > last_year:
        # 跨年：重置為新年度第一期
        return current_roc_year * 1000000 + 1
    else:
        # 同年：直接 +1
        return last_issue + 1


def get_latest_issue(filename):
    if not os.path.exists(filename):
        return 0
    try:
        with open(filename, 'r', encoding='utf-8-sig', errors='ignore') as f:
            reader = list(csv.reader(f))
            valid_rows = [row for row in reader if row and str(row[0]).strip().isdigit()]
            if valid_rows:
                return int(str(valid_rows[-1][0]).strip())
    except Exception:
        pass
    return 0


def format_date(iso_date):
    date_part = str(iso_date).split('T')[0]
    parts = date_part.split('-')
    if len(parts) == 3:
        return f"{parts[0]}/{parts[1].zfill(2)}/{parts[2].zfill(2)}"
    return str(iso_date)


def _fetch_period_json(game_code, direct_url, period):
    last_error = None

    # 策略 1：優先走 Google Cloud 台灣機房中繼
    try:
        resp = requests.get(
            PROXY_URL,
            params={"game": game_code, "period": str(period)},
            headers={"X-API-KEY": PROXY_API_KEY},
            timeout=45,
        )
        if resp.status_code == 200:
            return resp.json(), None
        last_error = f"GCP 台灣中繼 HTTP {resp.status_code}: {resp.text[:120]}"
    except Exception as e:
        last_error = f"GCP 台灣中繼錯誤: {e}"

    # 策略 2：備援直連台彩官方 API（若在台灣本機執行時可直接成功）
    try:
        resp = requests.get(
            direct_url,
            params={"period": str(period)},
            headers=HEADERS,
            timeout=15,
        )
        if resp.status_code == 200:
            return resp.json(), None
        last_error = f"台彩直連 HTTP {resp.status_code} ({last_error})"
    except Exception as e:
        last_error = f"台彩直連錯誤: {e} ({last_error})"

    return None, last_error


def query_period(game_code, direct_url, period, res_key=None):
    data, err = _fetch_period_json(game_code, direct_url, period)
    if err or data is None:
        print(f"⚠️ 查詢第{period}期時發生錯誤: {err}")
        return None, True

    if data.get("rtCode") != 0:
        return None, False

    content = data.get("content") or {}
    # 自動偵測回傳的資料key
    if res_key:
        res_list = content.get(res_key)
    else:
        res_list = (content.get("daily539Res") or
                    content.get("superLotto638Res") or
                    content.get("bigLottoRes") or
                    content.get("lotto649Res"))
    if not res_list:
        return None, False
    return res_list[0], False


def fetch_539():
    last_issue = get_latest_issue(FILE_539)
    print(f"📌 [今彩539] 目前CSV最後一期：{last_issue}")
    found = False
    had_error = False
    next_issue = get_next_issue(last_issue)
    for offset in range(0, MAX_LOOKAHEAD):
        item, is_err = query_period("539", API_539, next_issue)
        if is_err:
            had_error = True
            break
        if not item:
            break
        date = format_date(item.get("lotteryDate", ""))
        nums = item.get("drawNumberSize") or []
        nums = [str(n).zfill(2) for n in nums][:5]
        if len(nums) != 5:
            print(f"⚠️ [今彩539] 第{next_issue}期號碼數量異常，略過: {nums}")
            next_issue += 1
            continue
        total_sum = str(sum(int(n) for n in nums))
        row = [str(next_issue), date] + nums + [total_sum]
        with open(FILE_539, 'a', newline='', encoding='utf-8-sig') as f:
            csv.writer(f).writerow(row)
        print(f"✅ 成功補進 今彩539 第 {next_issue} 期 ({date}): {nums}")
        found = True
        next_issue += 1
        time.sleep(0.5)
    if had_error:
        print("❌ [今彩539] 抓取失敗，請檢查連線或 Cloud Run 狀態。")
    elif not found:
        print("⏸️ [今彩539] 目前已是最新。")
    return had_error


def fetch_weili():
    last_issue = get_latest_issue(FILE_WEILI)
    print(f"📌 [威力彩] 目前CSV最後一期：{last_issue}")
    found = False
    had_error = False
    next_issue = get_next_issue(last_issue)
    for offset in range(0, MAX_LOOKAHEAD):
        item, is_err = query_period("weili", API_WEILI, next_issue)
        if is_err:
            had_error = True
            break
        if not item:
            break
        date = format_date(item.get("lotteryDate", ""))
        size_arr = item.get("drawNumberSize") or []
        if len(size_arr) != 7:
            print(f"⚠️ [威力彩] 第{next_issue}期號碼數量異常，略過: {size_arr}")
            next_issue += 1
            continue
        nums = [str(n).zfill(2) for n in size_arr[:6]]
        second_area = str(size_arr[6]).zfill(2)
        row = [str(next_issue), date] + nums + [second_area]
        with open(FILE_WEILI, 'a', newline='', encoding='utf-8-sig') as f:
            csv.writer(f).writerow(row)
        print(f"✅ 成功補進 威力彩 第 {next_issue} 期 ({date}): {nums} + 第二區 {second_area}")
        found = True
        next_issue += 1
        time.sleep(0.5)
    if had_error:
        print("❌ [威力彩] 抓取失敗，請檢查連線或 Cloud Run 狀態。")
    elif not found:
        print("⏸️ [威力彩] 目前已是最新。")
    return had_error


def fetch_lotto():
    last_issue = get_latest_issue(FILE_LOTTO)
    print(f"📌 [大樂透] 目前CSV最後一期：{last_issue}")
    found = False
    had_error = False
    next_issue = get_next_issue(last_issue)
    for offset in range(0, MAX_LOOKAHEAD):
        item, is_err = query_period("lotto", API_LOTTO, next_issue)
        if is_err:
            had_error = True
            break
        if not item:
            break
        date = format_date(item.get("lotteryDate", ""))
        size_arr = item.get("drawNumberSize") or []
        # drawNumberSize 共7個數字：前6個為主號(已排序)，第7個為特別號
        if len(size_arr) != 7:
            print(f"⚠️ [大樂透] 第{next_issue}期號碼數量異常，略過: {size_arr}")
            next_issue += 1
            continue
        nums = [str(n).zfill(2) for n in size_arr[:6]]
        special_str = str(size_arr[6]).zfill(2)
        row = [str(next_issue), date] + nums + [special_str]
        with open(FILE_LOTTO, 'a', newline='', encoding='utf-8-sig') as f:
            csv.writer(f).writerow(row)
        print(f"✅ 成功補進 大樂透 第 {next_issue} 期 ({date}): {nums} + 特別號 {special_str}")
        found = True
        next_issue += 1
        time.sleep(0.5)
    if had_error:
        print("❌ [大樂透] 抓取失敗，請檢查連線或 Cloud Run 狀態。")
    elif not found:
        print("⏸️ [大樂透] 目前已是最新。")
    return had_error


if __name__ == "__main__":
    print("🚀 啟動台彩官方API爬取模式 (GCP 台灣機房中繼)...")
    err_539 = fetch_539()
    err_weili = fetch_weili()
    err_lotto = fetch_lotto()

    if err_539 or err_weili or err_lotto:
        print("🚨 部分或全部彩種抓取失敗，中止本次任務以便告警。")
        sys.exit(1)

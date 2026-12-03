import os
import sys
import csv
import time
import random
import cloudscraper

try:
    from curl_cffi import requests as curl_requests
    HAS_CURL_CFFI = True
except ImportError:
    HAS_CURL_CFFI = False

FILE_539   = '今彩539_歷史資料.csv'
FILE_WEILI = '威力彩_歷史資料.csv'
FILE_LOTTO = '大樂透_歷史資料.csv'

API_539   = "https://api.taiwanlottery.com/TLCAPIWeB/Lottery/Daily539Result"
API_WEILI = "https://api.taiwanlottery.com/TLCAPIWeB/Lottery/SuperLotto638Result"
API_LOTTO = "https://api.taiwanlottery.com/TLCAPIWeB/Lottery/Lotto649Result"

HOME_URL = "https://www.taiwanlottery.com/"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
    "Origin": "https://www.taiwanlottery.com",
    "Referer": "https://www.taiwanlottery.com/",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-site",
}

MAX_LOOKAHEAD = 5

_curl_session = None
_scraper_session = None


def get_curl_session():
    global _curl_session
    if _curl_session is None and HAS_CURL_CFFI:
        try:
            _curl_session = curl_requests.Session(impersonate="chrome")
        except Exception:
            _curl_session = curl_requests.Session(impersonate="chrome124")
        # 先訪問首頁取得基本 Cookie
        try:
            _curl_session.get(HOME_URL, headers={"Accept-Language": HEADERS["Accept-Language"]}, timeout=15)
        except Exception:
            pass
    return _curl_session


def get_scraper_session():
    global _scraper_session
    if _scraper_session is None:
        _scraper_session = cloudscraper.create_scraper(
            browser={"browser": "chrome", "platform": "windows", "mobile": False}
        )
        try:
            _scraper_session.get(HOME_URL, headers=HEADERS, timeout=15)
        except Exception:
            pass
    return _scraper_session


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


def _fetch_json(url, period):
    params = {"period": str(period)}
    last_error = None

    # 策略 1：使用 curl_cffi 模擬真實 Chrome TLS 指紋
    if HAS_CURL_CFFI:
        try:
            sess = get_curl_session()
            resp = sess.get(url, params=params, headers=HEADERS, timeout=15)
            if resp.status_code == 200:
                return resp.json(), None
            last_error = f"curl_cffi HTTP {resp.status_code}"
        except Exception as e:
            last_error = f"curl_cffi 錯誤: {e}"

    # 策略 2：退回使用 cloudscraper 重試
    try:
        scraper = get_scraper_session()
        resp = scraper.get(url, params=params, headers=HEADERS, timeout=15)
        if resp.status_code == 200:
            return resp.json(), None
        last_error = f"cloudscraper HTTP {resp.status_code} ({last_error})"
    except Exception as e:
        last_error = f"cloudscraper 錯誤: {e} ({last_error})"

    return None, last_error


def query_period(url, period, res_key=None):
    data, err = _fetch_json(url, period)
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
    for offset in range(1, MAX_LOOKAHEAD + 1):
        next_issue = last_issue + offset
        item, is_err = query_period(API_539, next_issue)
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
            continue
        total_sum = str(sum(int(n) for n in nums))
        row = [str(next_issue), date] + nums + [total_sum]
        with open(FILE_539, 'a', newline='', encoding='utf-8-sig') as f:
            csv.writer(f).writerow(row)
        print(f"✅ 成功補進 今彩539 第 {next_issue} 期 ({date}): {nums}")
        found = True
        time.sleep(random.uniform(1.0, 2.0))
    if had_error:
        print("❌ [今彩539] 連線受阻（疑似 403 封鎖），本次未能確認最新期數。")
    elif not found:
        print("⏸️ [今彩539] 目前已是最新。")
    return had_error


def fetch_weili():
    last_issue = get_latest_issue(FILE_WEILI)
    print(f"📌 [威力彩] 目前CSV最後一期：{last_issue}")
    found = False
    had_error = False
    for offset in range(1, MAX_LOOKAHEAD + 1):
        next_issue = last_issue + offset
        item, is_err = query_period(API_WEILI, next_issue)
        if is_err:
            had_error = True
            break
        if not item:
            break
        date = format_date(item.get("lotteryDate", ""))
        size_arr = item.get("drawNumberSize") or []
        if len(size_arr) != 7:
            print(f"⚠️ [威力彩] 第{next_issue}期號碼數量異常，略過: {size_arr}")
            continue
        nums = [str(n).zfill(2) for n in size_arr[:6]]
        second_area = str(size_arr[6]).zfill(2)
        row = [str(next_issue), date] + nums + [second_area]
        with open(FILE_WEILI, 'a', newline='', encoding='utf-8-sig') as f:
            csv.writer(f).writerow(row)
        print(f"✅ 成功補進 威力彩 第 {next_issue} 期 ({date}): {nums} + 第二區 {second_area}")
        found = True
        time.sleep(random.uniform(1.0, 2.0))
    if had_error:
        print("❌ [威力彩] 連線受阻（疑似 403 封鎖），本次未能確認最新期數。")
    elif not found:
        print("⏸️ [威力彩] 目前已是最新。")
    return had_error


def fetch_lotto():
    last_issue = get_latest_issue(FILE_LOTTO)
    print(f"📌 [大樂透] 目前CSV最後一期：{last_issue}")
    found = False
    had_error = False
    for offset in range(1, MAX_LOOKAHEAD + 1):
        next_issue = last_issue + offset
        item, is_err = query_period(API_LOTTO, next_issue)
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
            continue
        nums = [str(n).zfill(2) for n in size_arr[:6]]
        special_str = str(size_arr[6]).zfill(2)
        row = [str(next_issue), date] + nums + [special_str]
        with open(FILE_LOTTO, 'a', newline='', encoding='utf-8-sig') as f:
            csv.writer(f).writerow(row)
        print(f"✅ 成功補進 大樂透 第 {next_issue} 期 ({date}): {nums} + 特別號 {special_str}")
        found = True
        time.sleep(random.uniform(1.0, 2.0))
    if had_error:
        print("❌ [大樂透] 連線受阻（疑似 403 封鎖），本次未能確認最新期數。")
    elif not found:
        print("⏸️ [大樂透] 目前已是最新。")
    return had_error


if __name__ == "__main__":
    print("🚀 啟動台彩官方API爬取模式 (curl_cffi + cloudscraper 雙重備援)...")
    err_539 = fetch_539()
    err_weili = fetch_weili()
    err_lotto = fetch_lotto()

    if err_539 or err_weili or err_lotto:
        print("🚨 偵測到連線錯誤（可能是 GitHub 雲端 IP 遭台彩直接封鎖），中止本次任務以便告警。")
        sys.exit(1)

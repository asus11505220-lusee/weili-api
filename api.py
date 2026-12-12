from fastapi import FastAPI, HTTPException, Security, Query
from fastapi.security.api_key import APIKeyHeader
from fastapi.middleware.cors import CORSMiddleware
import os
import json
import time
import requests
import pandas as pd

import weili_v8_engine
import gichier539_engine
import dalotto_engine

# ── 回測結果記憶體快取（避免每次請求重跑耗時引擎）─────────────────
_backtest_cache: dict = {}   # key: (lottery_type, limit) → (timestamp, payload)
_CACHE_TTL = 3600            # 1 小時後過期，重新計算

def _file_cache_path(lottery_type: str, limit: int) -> str:
    return os.path.join(_BASE_DIR, f'{lottery_type}_backtest_{limit}.json')

def _load_file_cache(lottery_type: str, limit: int) -> dict | None:
    try:
        path = _file_cache_path(lottery_type, limit)
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
    except Exception:
        pass
    return None

def _save_file_cache(lottery_type: str, limit: int, payload: dict) -> None:
    try:
        path = _file_cache_path(lottery_type, limit)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False)
    except Exception:
        pass

app = FastAPI(title="生肖威力今彩大樂透 API (加密防護版)")

API_KEY = "Fortune2026-SuperKey"
api_key_header = APIKeyHeader(name="X-API-KEY", auto_error=False)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

async def check_api_key(api_key: str = Security(api_key_header)):
    if api_key == API_KEY:
        return api_key
    raise HTTPException(status_code=403, detail="🔒 密鑰錯誤或未授權，拒絕惡意連線！")

@app.get("/generate")
def generate_weili(zodiac_id: int = 1, api_key: str = Security(check_api_key)):
    return weili_v8_engine.get_prediction(zodiac_id)

@app.get("/generate_539")
def generate_539(zodiac_id: int = 1, api_key: str = Security(check_api_key)):
    return gichier539_engine.get_prediction(zodiac_id)

@app.get("/generate_lotto")
def generate_lotto(zodiac_id: int = 1, api_key: str = Security(check_api_key)):
    return dalotto_engine.get_prediction(zodiac_id)


# ── 生肖對照表 ─────────────────────────────────────────────────
_ZODIAC_LIST = [
    (1, '鼠', '🐀'), (2, '牛', '🐂'), (3, '虎', '🐅'), (4, '兔', '🐇'),
    (5, '龍', '🐉'), (6, '蛇', '🐍'), (7, '馬', '🐎'), (8, '羊', '🐑'),
    (9, '猴', '🐒'), (10, '雞', '🐓'), (11, '狗', '🐕'), (12, '豬', '🐖'),
]

_BASE_DIR = os.path.dirname(__file__)

# ── CSV 設定 ───────────────────────────────────────────────────
_LOTTERY_CFG = {
    'lotto':    ('大樂透_歷史資料.csv', ['n1','n2','n3','n4','n5','n6'], 'special'),
    'power':    ('威力彩_歷史資料.csv', ['n1','n2','n3','n4','n5','n6'], 'special'),
    'daily539': ('今彩539_歷史資料.csv', ['n1','n2','n3','n4','n5'],     None),
}

# 每個彩券類型的命中門檻（含特別號/第二區）
_LOTTERY_THRESHOLD = {'lotto': 2, 'power': 2, 'daily539': 2}

# 欄位名稱對應表，涵蓋大樂透、威力彩、今彩539 的各種標頭寫法
_COL_RENAME = {
    '期別': 'period', '期次': 'period', '期號': 'period',
    '開獎日期': 'date', '日期': 'date',
    '獎號1': 'n1', '第一區1': 'n1', '號碼1': 'n1',
    '獎號2': 'n2', '第一區2': 'n2', '號碼2': 'n2',
    '獎號3': 'n3', '第一區3': 'n3', '號碼3': 'n3',
    '獎號4': 'n4', '第一區4': 'n4', '號碼4': 'n4',
    '獎號5': 'n5', '第一區5': 'n5', '號碼5': 'n5',
    '獎號6': 'n6', '第一區6': 'n6', '號碼6': 'n6',
    '特別號': 'special', '第二區': 'special', '第二區號碼': 'special',
}


def _load_df(lottery_type: str) -> pd.DataFrame:
    cfg = _LOTTERY_CFG.get(lottery_type)
    if not cfg:
        raise ValueError(f"不支援的彩券類型: {lottery_type}")
    csv_name, num_cols, special_col = cfg
    has_special = special_col is not None
    path = os.path.join(_BASE_DIR, csv_name)
    if not os.path.exists(path):
        raise FileNotFoundError(f"找不到 {csv_name}")

    for enc in ('utf-8-sig', 'cp950', 'big5', 'utf-8'):
        try:
            df = pd.read_csv(path, encoding=enc)
            # 去除欄位名稱的 BOM 殘留與空白
            df.columns = [str(c).lstrip('\ufeff').strip() for c in df.columns]
            df = df.rename(columns=_COL_RENAME)

            # 位置式後備：若 header-based 對應失敗，按欄位順序強制命名
            if 'period' not in df.columns:
                raw = df.columns.tolist()
                pos_names = ['period', 'date'] + num_cols + (['special'] if has_special else [])
                if len(raw) >= len(pos_names):
                    df = df.rename(columns={raw[i]: pos_names[i] for i in range(len(pos_names))})

            if 'period' not in df.columns:
                continue

            df['period'] = pd.to_numeric(df['period'], errors='coerce')
            for c in num_cols:
                if c in df.columns:
                    df[c] = pd.to_numeric(df[c], errors='coerce')
            if has_special and 'special' in df.columns:
                df['special'] = pd.to_numeric(df['special'], errors='coerce')

            result = df.dropna(subset=['period']).sort_values('period').reset_index(drop=True)
            if not result.empty:
                return result
        except Exception:
            continue

    raise RuntimeError(f"無法解析 {csv_name}")


# ── 生肖幸運號計算 ─────────────────────────────────────────────

def _get_all_predictions(lottery_type: str) -> list:
    """呼叫對應引擎，一次取得全部 12 組預測。返回 [(zone1_list, zone2_or_None)] * 12。"""
    try:
        if lottery_type == 'lotto':
            return dalotto_engine.get_all_predictions()
        elif lottery_type == 'power':
            return weili_v8_engine.get_all_predictions()
        elif lottery_type == 'daily539':
            return gichier539_engine.get_all_predictions()
    except Exception:
        pass
    return [([], None)] * 12


def _calc_period_zodiac_hits(numbers: list, special, predictions: list, lottery_type: str) -> list:
    """以引擎實際預測號碼比對歷史開獎，計算每組生肖的命中數。"""
    actual_main = set(numbers)
    results = []
    for i, (pred_zone1, pred_zone2) in enumerate(predictions):
        zodiac_id = i + 1
        pred_set = set(pred_zone1)
        if lottery_type == 'lotto':
            hit_main = len(pred_set & actual_main)
            has_sp = (special is not None) and (special in pred_set)
            hit_count = hit_main + (1 if has_sp else 0)
        elif lottery_type == 'power':
            hit_main = len(pred_set & actual_main)
            has_sp = (special is not None) and (pred_zone2 is not None) and (pred_zone2 == special)
            hit_count = hit_main + (1 if has_sp else 0)
        else:  # daily539
            hit_count = len(pred_set & actual_main)
            has_sp = False
        results.append({'zodiac_id': zodiac_id, 'hit_count': hit_count, 'has_special': has_sp})
    return results


# ── /api/v1/lotto/latest ──────────────────────────────────────
@app.get("/api/v1/lotto/latest")
def latest_lotto():
    try:
        df = _load_df('lotto')
        if df.empty:
            return {"status": "error", "error_message": "無大樂透歷史資料",
                    "draw_date": "", "draw_term": "", "numbers": [], "special_number": None, "cached": False}
        row = df.iloc[-1]
        numbers = [int(row[c]) for c in ['n1','n2','n3','n4','n5','n6'] if c in row and pd.notna(row[c])]
        special = int(row['special']) if 'special' in row.index and pd.notna(row['special']) else None
        return {
            "status": "ok",
            "draw_term": str(int(row['period'])),
            "draw_date": str(row.get('date', '')),
            "numbers": numbers,
            "special_number": special,
            "cached": False,
        }
    except Exception as e:
        return {"status": "error", "error_message": str(e),
                "draw_date": "", "draw_term": "", "numbers": [], "special_number": None, "cached": False}


# ── /api/v1/backtest ─────────────────────────────────────────
@app.get("/api/v1/backtest")
def backtest(
    lottery_type: str = Query('lotto', alias='type'),
    limit: int = Query(15),
    bust_cache: int = Query(0),
):
    threshold = _LOTTERY_THRESHOLD.get(lottery_type, 2)
    try:
        cfg = _LOTTERY_CFG.get(lottery_type)
        if not cfg:
            raise ValueError(f"不支援的彩券類型: {lottery_type}")

        # 快取命中：直接回傳已計算結果（bust_cache=1 時強制跳過）
        cache_key = (lottery_type, limit)
        if not bust_cache:
            # 1. 記憶體快取
            cached = _backtest_cache.get(cache_key)
            if cached:
                ts, payload = cached
                if time.time() - ts < _CACHE_TTL:
                    payload['cached'] = True
                    return payload
            # 2. 磁碟快取（GitHub Actions 預計算結果，打包進 image）
            file_payload = _load_file_cache(lottery_type, limit)
            if file_payload:
                file_payload['cached'] = True
                _backtest_cache[cache_key] = (time.time(), file_payload)
                return file_payload

        _, num_cols, special_col = cfg
        df = _load_df(lottery_type)
        if df.empty:
            return {
                "status": "error", "error_message": "無歷史資料",
                "lottery_type": lottery_type, "threshold": threshold,
                "total_periods": 0,
                "summary": {"max_hits_count": 0, "max_hits_occurrences": 0},
                "data": [], "cached": False,
            }

        # 大樂透：使用引擎內建的 out-of-sample 回測（每期用截止前的資料預測）
        if lottery_type == 'lotto':
            raw_detail = dalotto_engine.get_backtest_detail(limit)
            results = []
            all_hit_counts = []
            for entry in raw_detail:
                all_hits = entry['zodiac_hits']
                all_hit_counts.extend(h['hit_count'] for h in all_hits if h['hit_count'] > 0)
                qualifying = [h for h in all_hits if h['hit_count'] >= threshold]
                results.append({
                    "draw_term":   entry['draw_term'],
                    "draw_date":   entry['draw_date'],
                    "zodiac_hits": qualifying,
                })
        elif lottery_type == 'power':
            # 威力彩：使用引擎內建的 out-of-sample 回測
            raw_detail = weili_v8_engine.get_backtest_detail(limit)
            results = []
            all_hit_counts = []
            for entry in raw_detail:
                all_hits = entry['zodiac_hits']
                all_hit_counts.extend(h['hit_count'] for h in all_hits if h['hit_count'] > 0)
                qualifying = [h for h in all_hits if h['hit_count'] >= threshold]
                results.append({
                    "draw_term":   entry['draw_term'],
                    "draw_date":   entry['draw_date'],
                    "zodiac_hits": qualifying,
                })
        else:
            # 今彩539：使用引擎內建的 out-of-sample 回測
            raw_detail = gichier539_engine.get_backtest_detail(limit)
            results = []
            all_hit_counts = []
            for entry in raw_detail:
                all_hits = entry['zodiac_hits']
                all_hit_counts.extend(h['hit_count'] for h in all_hits if h['hit_count'] > 0)
                qualifying = [h for h in all_hits if h['hit_count'] >= threshold]
                results.append({
                    "draw_term":   entry['draw_term'],
                    "draw_date":   entry['draw_date'],
                    "zodiac_hits": qualifying,
                })

        max_count = max(all_hit_counts) if all_hit_counts else 0
        occurrences = all_hit_counts.count(max_count) if max_count > 0 else 0

        payload = {
            "status": "ok",
            "lottery_type": lottery_type,
            "threshold": threshold,
            "total_periods": len(results),
            "summary": {"max_hits_count": max_count, "max_hits_occurrences": occurrences},
            "data": results,
            "cached": False,
        }
        _backtest_cache[cache_key] = (time.time(), payload)
        _save_file_cache(lottery_type, limit, payload)  # 持久化，重啟後仍有效
        return payload
    except Exception as e:
        return {
            "status": "error", "error_message": str(e),
            "lottery_type": lottery_type, "threshold": threshold,
            "total_periods": 0,
            "summary": {"max_hits_count": 0, "max_hits_occurrences": 0},
            "data": [], "cached": False,
        }


# ── /run_crawler ──────────────────────────────────────────────
# 由 Google Cloud Scheduler 每日呼叫，抓取台彩最新開獎並推回 GitHub
@app.get("/run_crawler")
def run_crawler(api_key: str = Security(check_api_key)):
    import subprocess, sys, traceback

    github_token = os.environ.get("GITHUB_TOKEN", "")
    if not github_token:
        raise HTTPException(status_code=500, detail="GITHUB_TOKEN 未設定")

    try:
        # 執行 crawler.py
        result = subprocess.run(
            [sys.executable, os.path.join(_BASE_DIR, "crawler.py")],
            capture_output=True, text=True, timeout=120
        )
        crawler_stdout = result.stdout
        crawler_stderr = result.stderr
        crawler_ok = result.returncode == 0
    except Exception as e:
        return {"status": "error", "step": "crawler", "detail": str(e)}

    # 推回 GitHub
    push_log = []
    push_ok = False
    try:
        import base64, urllib.request, urllib.error, urllib.parse

        # 讀取 repo 資訊（從 git remote）
        repo_result = subprocess.run(
            ["git", "-C", _BASE_DIR, "remote", "get-url", "origin"],
            capture_output=True, text=True
        )
        remote_url = repo_result.stdout.strip()
        # 解析 owner/repo，支援 https://github.com/owner/repo.git 格式
        import re
        m = re.search(r'github\.com[:/](.+?)(?:\.git)?$', remote_url)
        if not m:
            raise ValueError(f"無法解析 remote URL: {remote_url}")
        repo_path = m.group(1)  # e.g. "username/reponame"

        csv_files = [
            "今彩539_歷史資料.csv",
            "威力彩_歷史資料.csv",
            "大樂透_歷史資料.csv",
        ]

        api_base = f"https://api.github.com/repos/{repo_path}/contents"
        headers_base = {
            "Authorization": f"token {github_token}",
            "Accept": "application/vnd.github.v3+json",
            "Content-Type": "application/json",
            "User-Agent": "cloud-run-crawler",
        }

        for csv_name in csv_files:
            csv_path = os.path.join(_BASE_DIR, csv_name)
            if not os.path.exists(csv_path):
                push_log.append(f"{csv_name}: 檔案不存在，跳過")
                continue

            # 讀取本地 CSV
            with open(csv_path, "rb") as f:
                content_bytes = f.read()
            content_b64 = base64.b64encode(content_bytes).decode()

            # 取得目前 GitHub 上的 SHA（PUT 需要）
            get_url = f"{api_base}/{urllib.parse.quote(csv_name)}"
            get_req = urllib.request.Request(get_url, headers=headers_base, method="GET")
            try:
                with urllib.request.urlopen(get_req) as resp:
                    file_info = json.loads(resp.read())
                    sha = file_info.get("sha", "")
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    sha = ""  # 新檔案
                else:
                    push_log.append(f"{csv_name}: 取得SHA失敗 ({e.code})")
                    continue

            # 上傳（PUT）
            put_body = json.dumps({
                "message": f"[auto] 更新 {csv_name}",
                "content": content_b64,
                "sha": sha,
                "committer": {
                    "name": "Cloud Run Crawler",
                    "email": "crawler@cloud-run.local"
                }
            }).encode()

            put_req = urllib.request.Request(
                get_url,
                data=put_body,
                headers=headers_base,
                method="PUT"
            )
            try:
                with urllib.request.urlopen(put_req) as resp:
                    resp_data = json.loads(resp.read())
                    commit_sha = resp_data.get("commit", {}).get("sha", "")[:7]
                    push_log.append(f"{csv_name}: ✅ 推送成功 ({commit_sha})")
            except urllib.error.HTTPError as e:
                err_body = e.read().decode()
                push_log.append(f"{csv_name}: ❌ 推送失敗 ({e.code}) {err_body[:100]}")

        push_ok = all("✅" in l for l in push_log)

    except Exception as e:
        push_log.append(f"推送異常: {traceback.format_exc()[:300]}")

    return {
        "status": "ok" if crawler_ok and push_ok else "partial",
        "crawler_ok": crawler_ok,
        "crawler_stdout": crawler_stdout[-2000:] if crawler_stdout else "",
        "crawler_stderr": crawler_stderr[-500:] if crawler_stderr else "",
        "push_log": push_log,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
    }


# ── /api/v1/tl_proxy ──────────────────────────────────────────
# 台灣機房中繼通道：專供 GitHub Actions 查詢台彩官方 API（僅限三個白名單彩種）
_TL_PROXY_ENDPOINTS = {
    "539":   "https://api.taiwanlottery.com/TLCAPIWeB/Lottery/Daily539Result",
    "weili": "https://api.taiwanlottery.com/TLCAPIWeB/Lottery/SuperLotto638Result",
    "lotto": "https://api.taiwanlottery.com/TLCAPIWeB/Lottery/Lotto649Result",
}

_TL_PROXY_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://www.taiwanlottery.com/",
}


@app.get("/api/v1/tl_proxy")
def tl_proxy(
    game: str = Query(..., description="彩種代碼：539、weili 或 lotto"),
    period: str = Query(..., description="純數字期別，例如 115000110"),
    api_key: str = Security(check_api_key),
):
    target_url = _TL_PROXY_ENDPOINTS.get(game)
    if not target_url:
        raise HTTPException(status_code=400, detail="不支援的彩種代碼，僅限 539 / weili / lotto")
    if not period.isdigit() or len(period) > 15:
        raise HTTPException(status_code=400, detail="期別格式錯誤，必須為純數字")

    try:
        resp = requests.get(
            target_url,
            params={"period": period},
            headers=_TL_PROXY_HEADERS,
            timeout=15,
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"連線台彩 API 失敗: {e}")

    if resp.status_code != 200:
        raise HTTPException(status_code=resp.status_code, detail=f"台彩 API 回傳 HTTP {resp.status_code}")

    try:
        return resp.json()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"台彩回傳格式非 JSON: {e}")

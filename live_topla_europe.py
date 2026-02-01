import requests
import time
import random
import uuid
import re
import os
import sys
from urllib.parse import urlencode
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from rich.console import Console
from rich.panel import Panel
from rich.align import Align
from lib.sign import Sign
from lib.utils import md5stub

console = Console()
io_lock = Lock()
metrics_lock = Lock()

metrics = {
    "total": 0,
    "success": 0,
    "fail": 0,
    "found": 0,
    "unique": 0,
    "filtered": 0
}

cached_emails = set()
DB_PATH = "blacklist/live-follow-blacklist.txt"
OUTPUT_PATH = "live-mail.txt"

def generate_nonce(n=19):
    return "".join(str(random.randint(0, 9)) for _ in range(n))

def generate_guid():
    return str(uuid.uuid4())

def parse_identifiers(raw_text):
    if not raw_text: return []
    return list(set(re.findall(r"[A-Za-z0-9._%+-]+@gmail\.com", raw_text, re.IGNORECASE)))

def construct_payload(cursor_time=0):
    timestamp_ms = int(time.time() * 1000)
    timestamp_s = int(time.time())
    if cursor_time == 0:
        cursor_time = timestamp_ms
    
    return {
        "content_type": 0,
        "style": 2,
        "channel_id": 21,
        "sub_channel_id": 0,
        "tab_id": 1,
        "type": "live",
        "sub_type": "live",
        "req_type": 0,
        "cate_id": 0,
        "max_time": cursor_time,
        "req_from": "vertical_following_no_more",
        "draw_room_id": 7576196058317966135,
        "device_platform": "android",
        "os": "android",
        "ssmix": "a",
        "_rticket": timestamp_ms,
        "channel": "googleplay",
        "aid": 1233,
        "app_name": "musical_ly",
        "version_code": 400703,
        "version_name": "40.7.3",
        "manifest_version_code": 2024007030,
        "update_version_code": 2024007030,
        "ab_version": "40.7.3",
        "resolution": "1600*900",
        "dpi": 320,
        "device_type": "SM-S9180",
        "device_brand": "samsung",
        "language": "en",
        "os_api": 28,
        "os_version": "9",
        "ac": "wifi",
        "is_pad": 0,
        "current_region": "US",
        "app_type": "normal",
        "sys_region": "US",
        "last_install_time": 1762522495,
        "mcc_mnc": "28601",
        "timezone_name": "Africa/Nairobi",
        "carrier_region_v2": 286,
        "residence": "US",
        "app_language": "en",
        "carrier_region": "US",
        "timezone_offset": 10800,
        "host_abi": "arm64-v8a",
        "locale": "en-US",
        "content_language": "en,",
        "ac2": "wifi5g",
        "uoo": 0,
        "op_region": "US",
        "build_number": "40.7.3",
        "region": "US",
        "ts": timestamp_s,
        "iid": generate_nonce(),
        "device_id": generate_nonce(),
        "webcast_sdk_version": 3980,
        "webcast_language": "en-US",
        "webcast_locale": "en_US",
        "effect_sdk_version": "19.3.0",
        "current_network_quality_info": "{}",
        "rid": generate_guid()
    }

def sign_request(params_str, body_content, sid):
    return Sign(
        params_str,
        headers={
            "x-ss-stub": md5stub(body_content),
            "Passport-Sdk-Version": "19",
            "Sdk-Version": "2",
            "Multi-login": "1",
            "User-Agent": "com.zhiliaoapp.musically/320905 (Linux; Android 7.1.2; SM-G930F)",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Cookie": f"sessionid={sid}"
        },
    )

def execute_network_call(sid, cursor, timeout=10):
    payload = construct_payload(cursor)
    encoded_params = urlencode(payload)
    
    try:
        signed_headers = sign_request(encoded_params, "", sid)
        response = requests.get(
            "https://webcast16-normal-useast5.tiktokv.us/webcast/feed/", 
            params=payload, 
            headers=signed_headers, 
            timeout=timeout
        )
        return response.json()
    except:
        return None

def persist_record(uid, mail):
    with io_lock:
        try:
            with open(OUTPUT_PATH, "a", encoding="utf-8") as f_out:
                f_out.write(f"{uid}:{mail}\n")
            
            os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
            with open(DB_PATH, "a", encoding="utf-8") as f_db:
                f_db.write(f"{uid}:{mail}\n")
        except:
            pass

def hydrate_cache():
    if os.path.exists(DB_PATH):
        try:
            with open(DB_PATH, "r", encoding="utf-8") as f:
                for line in f:
                    parts = line.strip().split(":", 1)
                    if len(parts) == 2:
                        cached_emails.add(parts[1])
        except:
            pass

def analyze_data(dataset, constraints):
    if not dataset or "data" not in dataset:
        return 0
    
    extracted_cursor = 0
    if "extra" in dataset:
        extracted_cursor = dataset.get("extra", {}).get("max_time", 0)

    items = dataset.get("data", [])
    if not items:
        return extracted_cursor

    for entry in items:
        try:
            core_data = entry.get("data", {})
            if not core_data: continue
            
            owner_data = core_data.get("owner", {})
            if not owner_data: continue
            
            stats_info = owner_data.get("follow_info", {})
            f_count = stats_info.get("follower_count", 0)
            v_count = core_data.get("user_count", 0)
            
            if not (constraints["min_f"] <= f_count <= constraints["max_f"]):
                with metrics_lock: metrics["filtered"] += 1
                continue
                
            if not (constraints["min_v"] <= v_count <= constraints["max_v"]):
                with metrics_lock: metrics["filtered"] += 1
                continue
            
            user_id = owner_data.get("display_id") or owner_data.get("unique_id", "")
            bio_text = owner_data.get("bio_description", "") or ""
            nick_text = owner_data.get("nickname", "") or ""
            
            found_mails = parse_identifiers(f"{bio_text} {nick_text} {user_id}")
            
            for mail in found_mails:
                if mail not in cached_emails:
                    cached_emails.add(mail)
                    persist_record(user_id, mail)
                    with metrics_lock:
                        metrics["found"] += 1
                        metrics["unique"] += 1
                        console.print(f"[bold green][+] BULUNDU: {user_id}:{mail}[/bold green]")
        except:
            continue
            
    return extracted_cursor

def stream_processor(sid, criteria):
    cursor = 0
    while True:
        data = execute_network_call(sid, cursor)
        
        with metrics_lock:
            metrics["total"] += 1
            if metrics["total"] % 50 == 0:
                console.print(f"[yellow][*] Toplam İstek: {metrics['total']} | Bulunan: {metrics['found']} | Eşsiz: {len(cached_emails)}[/yellow]")

        if data:
            with metrics_lock: metrics["success"] += 1
            cursor = analyze_data(data, criteria)
        else:
            with metrics_lock: metrics["fail"] += 1

def initialize_system():
    console.clear()
    hydrate_cache()
    
    console.print(Panel(Align.center(f"[bold magenta]TIKTOK LIVE v2.0[/bold magenta]\n[white]Mevcut Mailler: {len(cached_emails)}[/white]"), style="bold green"))
    
    sess_id = console.input("[bold yellow]Session ID: [/bold yellow]").strip()
    try:
        min_f = int(console.input("[bold cyan]Min Takipçi (0): [/bold cyan]") or 0)
        max_f = int(console.input("[bold cyan]Max Takipçi (999m): [/bold cyan]") or 999999999)
        min_v = int(console.input("[bold cyan]Min İzleyici (0): [/bold cyan]") or 0)
        max_v = int(console.input("[bold cyan]Max İzleyici (999m): [/bold cyan]") or 999999999)
    except ValueError:
        console.print("[bold red]Lütfen geçerli sayı girin![/bold red]")
        return

    config_criteria = {
        "min_f": min_f,
        "max_f": max_f,
        "min_v": min_v,
        "max_v": max_v
    }
    
    console.print(f"\n[bold cyan]Servis başlatılıyor...[/bold cyan]")
    time.sleep(1)
    
    with ThreadPoolExecutor(max_workers=180) as pool:
        for _ in range(180):
            pool.submit(stream_processor, sess_id, config_criteria)
        try:
            while True: time.sleep(1)
        except KeyboardInterrupt:
            console.print("\n[bold red]İşlem sonlandırıldı.[/bold red]")
            os._exit(0)

if __name__ == "__main__":
    initialize_system()
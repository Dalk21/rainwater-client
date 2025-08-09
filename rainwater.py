import base64
import os
import json
import paho.mqtt.client as mqtt
from datetime import datetime, timezone
import xml.etree.ElementTree as ET
import subprocess
import shutil
import sys
import threading
import traceback
import time

import socket
import struct

import ctypes

global API_SERVER, apiKey
API_SERVER = ""
apiKey = ""
APP_VERSION = "1.0.0 beta 24"
CONFIG_FILE = "config.xml"
IMAGE_TOPIC = "i2/radar"
BUNDLE_TOPIC = "i2/bundle"

CACHE_FILE = "cache"
cached_filenames = set()

cfg_path = r"C:\\Program Files (x86)\\TWC\\i2\\Managed\\Config\\MachineProductCfg.xml"
mqtt_topic = "connection/machineproductcfg"
cache_timestamp = None

import requests

def check_for_updates(api_url, current_version, api_key):
    try:
        url = f"{api_url}/api/version?apiKey={api_key}"
        r = requests.get(url, timeout=5)
        if r.status_code != 200:
            log(f"[-] Version check failed: {r.status_code}", level="DEBUG")
            return

        version_data = r.json()
        latest_version = version_data.get("srv", "")
        if latest_version and latest_version != current_version:
            log(f"[UPDATE] New version available: {latest_version}", level="LOG")
            return True
    except Exception as e:
        log(f"[-] Error checking for update: {e}", level="DEBUG")

    return False

def read_cfg_file():
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            return f.read()
    except Exception as e:
        return f"<!-- Error reading file: {e} -->"

def send_cfg(client, apiServer, key):
    global cache_timestamp
    if not os.path.exists(cfg_path):
        return

    mod_time = os.path.getmtime(cfg_path)
    if mod_time != cache_timestamp:
        data = read_cfg_file()
        payload = {
            "timestamp": int(time.time()),
            "data": data
        }
        client.publish(mqtt_topic, json.dumps(payload))
        cache_timestamp = mod_time

def update_check_loop(apiServer, key):
    while True:
        if check_for_updates(apiServer, APP_VERSION, key):
                log("[UPDATE] Downloading new version...", level="LOG")
                download_and_launch_updater(apiServer, key)
                sys.exit(0)
        time.sleep(300)

def monitor_cfg_file(client, apiServer, key):
    while True:
        time.sleep(2)
        send_cfg(client, apiServer, key)
        time.sleep(8)

def keepalive_cfg(client):
    while True:
        if os.path.exists(cfg_path):
            data = read_cfg_file()
            payload = {
                "timestamp": int(time.time()),
                "data": data
            }
            client.publish(mqtt_topic, json.dumps(payload))
        time.sleep(300)

def load_cache():
    global cached_filenames
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            cached_filenames = set(line.strip() for line in f if line.strip())

def add_to_cache(filename):
    if filename not in cached_filenames:
        cached_filenames.add(filename)
        try:
            with open(CACHE_FILE, "a", encoding="utf-8") as f:
                f.write(filename + "\n")
            log(f"[CACHE] Added {filename} to cache", level="DEBUG")
        except Exception as e:
            log(f"[-] Failed to write to cache file: {e}", level="DEBUG")

def is_in_cache(filename, cache_path="cache"):
    if not os.path.exists(cache_path):
        return False 

    with open(cache_path, "r") as f:
        cached_files = {line.strip() for line in f if line.strip()}
    
    return filename in cached_files

LOG_LEVELS = {
    "DEBUG": 0,
    "LOG": 1,
}

current_log_level = LOG_LEVELS["DEBUG"]

def log(msg, level="DEBUG"):
    level = level.upper()
    if level not in LOG_LEVELS:
        level = "DEBUG"
    if LOG_LEVELS[level] >= current_log_level:
        print(msg)

def create_default_config():
    default_xml = """<?xml version="1.0" encoding="UTF-8"?>
<mqtt>
    <server>mqtt.example.com</server>
    <port>1883</port>
    <apiKey>YOUR_API_KEY_HERE</apiKey>
    <topics>
        <topic>i2/radar</topic>
        <topic>i2/data</topic>
    </topics>
    <tls>False</tls>
    <logLevel>DEBUG</logLevel>
</mqtt>
"""
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        f.write(default_xml)
    print(f"[CONFIG] {CONFIG_FILE} created with default values. Please edit it and rerun.")
    sys.exit(0)

def load_config():
    global current_log_level

    if not os.path.exists(CONFIG_FILE):
        create_default_config()

    tree = ET.parse(CONFIG_FILE)
    root = tree.getroot()

    if root.tag != "mqtt":
        print(f"[-] Invalid {CONFIG_FILE}: root element is not <mqtt>")
        sys.exit(1)

    server = root.findtext("server", default="mqtt.example.com")
    port = int(root.findtext("port", default="1883"))
    tls = bool(root.findtext("tls", default=True))
    if root.findtext("tls") == "false":
        tls = False
    if root.findtext("tls") == "False":
        tls = False
    if root.findtext("tls") == "true":
        tls = True
    apiKey = root.findtext("apiKey", default="")
    topics_node = root.find("topics")
    topics = [t.text for t in topics_node.findall("topic")] if topics_node is not None else []

    log_level_node = root.find("logLevel")
    if log_level_node is not None:
        level = log_level_node.text.strip().upper()
        if level in LOG_LEVELS:
            current_log_level = LOG_LEVELS[level]

    return {
        "server": server,
        "port": port,
        "apiKey": apiKey,
        "topics": topics,
        "tls": tls
    }

def prettify_xml(elem):
    from xml.dom import minidom
    rough_string = ET.tostring(elem, 'utf-8')
    reparsed = minidom.parseString(rough_string)
    return reparsed.toprettyxml(indent=" ")

def handle_work_request(command):
    exec_path = r"C:/Program Files (x86)/TWC/i2/exec.exe"
    try:
        full_cmd = [exec_path, "-async", command]
        subprocess.Popen(full_cmd, shell=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log(f"[WORK] Executed: {command}", level="DEBUG")
    except Exception as e:
        log(f"[-] Failed to execute work request: {e}", level="DEBUG")

def on_connect(client, userdata, flags, reasonCode, properties=None):
    log(f"[+] Connected to MQTT broker with code {reasonCode}", level="LOG")
    for topic in userdata["topics"]:
        client.subscribe(topic)
        log(f"[SUB] Subscribed to topic: {topic}", level="DEBUG")
    send_cfg(client, API_SERVER, apiKey)
    threading.Thread(target=monitor_cfg_file, args=(client, API_SERVER, apiKey), daemon=True).start()
    threading.Thread(target=keepalive_cfg, args=(client,), daemon=True).start()
    threading.Thread(target=hourly_resubscribe_loop, args=(client, userdata["topics"]), daemon=True).start()

def on_disconnect(client, userdata, rc, ok=None, okagain=None):
    log(f"[-] Disconnected from MQTT broker with code {rc}", level="LOG")
    os.system("title Rainwater Encoder - v1.0.0 beta 24 (disconnected)")

    if rc != 0:
        while True:
            try:
                os.system("title Rainwater Encoder - v1.0.0 beta 24 (reconnecting...)")
                log("[RECONNECT] Attempting to reconnect...", level="LOG")
                client.reconnect()

                if userdata and "topics" in userdata:
                    for topic in userdata["topics"]:
                        client.subscribe(topic)
                        log(f"[RESUB] Re-subscribed to topic: {topic}", level="DEBUG")

                os.system("title Rainwater Encoder - v1.0.0 beta 24 (connected)")
                break
            except Exception as e:
                log(f"[-] Reconnect failed: {e}", level="LOG")
                time.sleep(5)

def download_and_launch_updater(api_server, api_key):
    try:
        os.system("title Rainwater Encoder - v1.0.0 beta 24 (downloading update...)")
        update_dir = os.path.join(".", "temp", "update")
        os.makedirs(update_dir, exist_ok=True)

        updater_url = f"{api_server}/api/latest/updater.exe?apiKey={api_key}"
        updater_path = os.path.join(update_dir, "updater.exe")

        encoder_url = f"{api_server}/api/latest/encoder.exe?apiKey={api_key}"
        encoder_path = os.path.join(update_dir, "encoder_update.exe")

        r = requests.get(updater_url, stream=True, timeout=10)
        if r.status_code != 200:
            log(f"[-] Failed to download updater: HTTP {r.status_code}", level="LOG")
            return

        with open(updater_path, "wb") as f:
            for chunk in r.iter_content(1024 * 64):
                f.write(chunk)

        log(f"[UPDATE] Downloaded updater to {updater_path}", level="DEBUG")

        r2 = requests.get(encoder_url, stream=True, timeout=10)
        if r2.status_code != 200:
            log(f"[-] Failed to download encoder update: HTTP {r2.status_code}", level="LOG")
            return

        with open(encoder_path, "wb") as f:
            for chunk in r2.iter_content(1024 * 64):
                f.write(chunk)

        log(f"[UPDATE] Downloaded new encoder to {encoder_path}", level="DEBUG")

        current_exe = sys.executable
        log(f"[UPDATE] Launching updater to replace: {current_exe}", level="LOG")
        os.system("title Rainwater Encoder - Updating...")

        subprocess.Popen([
            updater_path,
            "-old", current_exe,
            "-new", encoder_path
        ], shell=False)

        time.sleep(1.0)
        os._exit(0)

    except Exception as e:
        log(f"[-] Update failed: {e}", level="DEBUG")


def delayed_exit():
    time.sleep(1.0)
    os._exit(0)


def on_message(client, userdata, msg, properties=None):
    threading.Thread(target=handle_message, args=(client, userdata, msg), daemon=True).start()

def hourly_resubscribe_loop(client, topics):
    while True:
        now = datetime.now()
        seconds_until_next_hour = 3600 - (now.minute * 60 + now.second)
        time.sleep(seconds_until_next_hour)

        log("[RECONNECT] Re-subscribing to all topics at top of the hour", level="LOG")
        for topic in topics:
            try:
                client.subscribe(topic)
                log(f"[RESUB] Re-subscribed to topic: {topic}", level="DEBUG")
            except Exception as e:
                log(f"[-] Failed to resubscribe to topic {topic}: {e}", level="DEBUG")


def handle_message(client, userdata, msg):
    topic = msg.topic
    payload = msg.payload.decode(errors="ignore")
    log(f"[MSG] Topic: {topic} | {len(payload)} bytes", level="DEBUG")

    obj = json.loads(payload)

    if obj.get("payloadType") and obj.get("payloadType") == "i2StarBundle":
        try:
            obj = json.loads(payload)
            file_name = obj.get("fileName") or obj.get("filename") or "unnamed_file"

            filename = os.path.abspath(os.path.join("./temp/bundles", file_name))

            b64data = obj.get("data")

            if not filename or not b64data:
                log("[-] Invalid image payload", level="DEBUG")
                return

            if is_in_cache(filename):
                return

            image_data = base64.b64decode(b64data)
            os.makedirs(os.path.dirname(filename), exist_ok=True)
            with open(filename, "wb") as f:
                f.write(image_data)
                f.flush()
                os.fsync(f.fileno())
            workReq = obj.get("workRequest", "").replace("{filepath}", os.path.abspath(filename))
            handle_work_request(workReq)
            add_to_cache(filename)

            log(f"[IMG] Saved bundle as {filename}", level="DEBUG")
            return
        except Exception as e:
            log(f"[-] Failed to parse bundle message: {e}", level="DEBUG")
            return
        print("goon")

    if topic == "i2/heartbeat":
        try:
            port = 123
            buf = 1024
            address = ('pool.ntp.org', port)
            msg = b'\x1b' + 47 * b'\0'

            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.settimeout(5)
                    s.sendto(msg, address)
                    msg, _ = s.recvfrom(buf)

                t = struct.unpack("!12I", msg)[10]
                t -= 2208988800
                utc_dt = datetime.utcfromtimestamp(t).replace(tzinfo=timezone.utc)
                formatted_time = utc_dt.strftime("%m/%d/%Y %H:%M:%S")
                handle_work_request(f"heartbeat(Time={formatted_time})")
            except Exception as e:
                return f"Failed to get NTP time: {e}"
            return
        except Exception as e:
            log(f"[-] Failed to parse image message: {e}", level="DEBUG")
            return

    if topic == IMAGE_TOPIC:
        try:
            obj = json.loads(payload)
            location = obj.get("location", "").strip()
            image_type = obj.get("imageType", "").strip()
            file_name = obj.get("fileName") or obj.get("filename") or "unnamed_file"

            filename = os.path.abspath(os.path.join("./temp/frames", location, image_type, file_name))

            b64data = obj.get("data")

            if not filename or not b64data:
                log("[-] Invalid image payload", level="DEBUG")
                return

            if is_in_cache(filename):
                return

            image_data = base64.b64decode(b64data)
            os.makedirs(os.path.dirname(filename), exist_ok=True)
            with open(filename, "wb") as f:
                f.write(image_data)
                f.flush()
                os.fsync(f.fileno())
            workReq = obj.get("workRequest", "").replace("{filepath}", os.path.abspath(filename))
            handle_work_request(workReq)
            add_to_cache(filename)
            log(f"[IMG] Saved image as {filename}", level="DEBUG")
            return
        except Exception as e:
            log(f"[-] Failed to parse image message: {e}", level="DEBUG")
            return

    try:
        parsed_json = json.loads(payload)
        os.makedirs("./temp", exist_ok=True)

        filename = parsed_json.get("fileName") or f"message_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xml"
        xml_data = parsed_json.get("data")

        if not xml_data:
            log("[-] No XML data found in payload", level="DEBUG")
            handle_work_request(parsed_json.get("workRequest"))
            return

        try:
            root_xml = ET.fromstring(xml_data)
        except ET.ParseError as e:
            log(f"[-] Invalid XML data: {e}", level="DEBUG")
            return

        filepath = os.path.join("./temp", filename)
        pretty_xml_str = prettify_xml(root_xml)
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(pretty_xml_str)
            f.flush()
            os.fsync(f.fileno())
        workReq = parsed_json.get("workRequest", "").replace("{filepath}", os.path.abspath(filepath))
        handle_work_request(workReq)


        log(f"[XML] Saved beautified XML data to {filepath}", level="DEBUG")

    except Exception as e:
        log(f"[-] Failed to save text message: {e}", level="DEBUG")

def main():
    config = load_config()

    temp_dir = "./temp"
    frames_dir = os.path.join(temp_dir, "frames")

    if os.path.exists(temp_dir):
        try:
            shutil.rmtree(temp_dir)
            log(f"[CLEANUP] Removed existing {temp_dir} directory", level="DEBUG")
        except Exception as e:
            log(f"[-] Failed to remove {temp_dir}: {e}", level="DEBUG")

    try:
        os.makedirs(frames_dir, exist_ok=True)
        log(f"[SETUP] Created {frames_dir} directory", level="DEBUG")
    except Exception as e:
        log(f"[-] Failed to create {frames_dir}: {e}", level="DEBUG")

    load_cache()

    print(r"""                                                                      
$$$$$$$\  $$\   $$\ $$\      $$\ $$$$$$$$\ $$$$$$$\                   
$$  __$$\ $$$\  $$ |$$ | $\  $$ |\__$$  __|$$  __$$\                  
$$ |  $$ |$$$$\ $$ |$$ |$$$\ $$ |   $$ |   $$ |  $$ |                 
$$$$$$$  |$$ $$\$$ |$$ $$ $$\$$ |   $$ |   $$$$$$$  |                 
$$  __$$< $$ \$$$$ |$$$$  _$$$$ |   $$ |   $$  __$$<                  
$$ |  $$ |$$ |\$$$ |$$$  / \$$$ |   $$ |   $$ |  $$ |                 
$$ |  $$ |$$ | \$$ |$$  /   \$$ |   $$ |   $$ |  $$ |                 
\__|  \__|\__|  \__|\__/     \__|   \__|   \__|  \__|                 
$$$$$$$$\                                     $$\                     
$$  _____|                                    $$ |                    
$$ |      $$$$$$$\   $$$$$$$\  $$$$$$\   $$$$$$$ | $$$$$$\   $$$$$$\  
$$$$$\    $$  __$$\ $$  _____|$$  __$$\ $$  __$$ |$$  __$$\ $$  __$$\ 
$$  __|   $$ |  $$ |$$ /      $$ /  $$ |$$ /  $$ |$$$$$$$$ |$$ |  \__|
$$ |      $$ |  $$ |$$ |      $$ |  $$ |$$ |  $$ |$$   ____|$$ |      
$$$$$$$$\ $$ |  $$ |\$$$$$$$\ \$$$$$$  |\$$$$$$$ |\$$$$$$$\ $$ |      
\________|\__|  \__| \_______| \______/  \_______| \_______|\__|      
                                                                      
                                                                      
                                                                      """)
    print("Rainwater I2 Data Encoder")
    print("Made by Dalked with love. Thank you for using!")
    print("Version 1.0.0 beta 24 built on 08-03-2025.")
    print("\n")

    os.system("title Rainwater Encoder - v1.0.0 beta 24 (checking for updates...)")
    API_SERVER = str(config["server"]) + ":" + str(config["port"])
    if config.get("tls") == True:
        API_SERVER = "https://" + API_SERVER
    else:
        API_SERVER = "http://" + API_SERVER
    if check_for_updates(API_SERVER, APP_VERSION, config["apiKey"]):
        log("[UPDATE] Downloading new version...", level="LOG")
        download_and_launch_updater(API_SERVER, config["apiKey"])
        sys.exit(0)
    thread = threading.Thread(target=update_check_loop, args=(API_SERVER, config["apiKey"]))
    thread.start()

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, transport="websockets", userdata=config)
    client.username_pw_set(config["apiKey"])

    if len(sys.argv) >= 3 and sys.argv[1] == "-s" and sys.argv[2] == "update":
        log("Update complete. Thank you for using Rainwater Encoder!", level="LOG")
        os.remove(os.path.join(os.path.dirname(sys.executable), "encoder_updater.exe"))

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message 
    apiKey = config.get("apiKey")
    if config.get("tls") == True:
        client.tls_set()
    client.connect(config["server"], config["port"])
    os.system("title Rainwater Encoder - v1.0.0 beta 24 (connected)")
    client.loop_forever()

if __name__ == "__main__":
    main()

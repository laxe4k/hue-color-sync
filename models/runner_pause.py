#!/usr/bin/env python3
"""
Script Hue Color Sync - Mode PAUSE : applique couleur API sur TOUTES les lumières (hors prises)
"""

import requests
import sys
import json
import time
import os

class HueColorSyncAPI:
    def __init__(self):
        self.HUE_IP, self.HUE_USERNAME = self.load_or_create_config()
        self.API_URL = "http://192.168.1.9:8765/infos"
        self.verify_bridge_connection()
        self.TARGET_LIGHT_IDS = self.get_all_light_ids_excluding_plugs()
        self.last_color = None  # Pour éviter les logs inutiles

    def _config_path(self):
        return os.getenv("HUE_CONFIG_FILE", "hue_config.json")

    def load_or_create_config(self):
        try:
            with open(self._config_path(), "r") as f:
                config = json.load(f)
            return config["hue_bridge_ip"], config["hue_username"]
        except:
            return self.auto_configure()

    def auto_configure(self):
        bridge_ip = self.find_hue_bridge()
        if not bridge_ip:
            bridge_ip = input("🔧 IP du pont Hue: ").strip()
            if not bridge_ip:
                sys.exit("❌ IP obligatoire")
        username = self.create_hue_user(bridge_ip)
        if not username:
            sys.exit("❌ Impossible de créer un utilisateur Hue")
        self.save_config(bridge_ip, username)
        return bridge_ip, username

    def find_hue_bridge(self):
        try:
            response = requests.get("https://discovery.meethue.com/", timeout=10)
            bridges = response.json()
            return bridges[0]["internalipaddress"] if bridges else None
        except:
            return None

    def create_hue_user(self, bridge_ip):
        print("⚠️ Appuie sur le bouton du pont Hue !")
        url = f"http://{bridge_ip}/api"
        data = {"devicetype": "spotify_color_sync#auto"}
        for _ in range(30):
            try:
                r = requests.post(url, json=data, timeout=5)
                result = r.json()[0]
                if "success" in result:
                    return result["success"]["username"]
                elif result.get("error", {}).get("type") == 101:
                    time.sleep(1)
            except:
                pass
        return None

    def save_config(self, ip, username):
        with open(self._config_path(), "w") as f:
            json.dump({"hue_bridge_ip": ip, "hue_username": username}, f, indent=2)

    def verify_bridge_connection(self):
        try:
            url = f"http://{self.HUE_IP}/api/{self.HUE_USERNAME}/config"
            r = requests.get(url, timeout=5)
            if r.status_code != 200:
                raise Exception(f"Code HTTP: {r.status_code}")
        except Exception as e:
            sys.exit(f"❌ Connexion au pont Hue impossible: {e}")

    def get_all_light_ids_excluding_plugs(self):
        try:
            url = f"http://{self.HUE_IP}/api/{self.HUE_USERNAME}/lights"
            r = requests.get(url, timeout=5)
            r.raise_for_status()
            lights = r.json()
            return [
                light_id for light_id, info in lights.items()
                if "plug" not in info.get("type", "").lower()
                and "on/off" not in info.get("type", "").lower()
            ]
        except Exception as e:
            sys.exit(f"❌ Erreur récupération lumières: {e}")

    def get_spotify_color_from_api(self):
        try:
            r = requests.get(self.API_URL, timeout=10)
            if r.status_code == 200:
                d = r.json()
                if d.get("status") == "success":
                    return (d["color"]["r"], d["color"]["g"], d["color"]["b"])
        except:
            pass
        return None

    def rgb_to_hue_xy(self, r, g, b):
        r, g, b = [v / 255.0 for v in (r, g, b)]

        def gamma(c):
            return pow((c + 0.055) / 1.055, 2.4) if c > 0.04045 else c / 12.92

        r, g, b = gamma(r), gamma(g), gamma(b)
        X = r * 0.6645 + g * 0.1543 + b * 0.1620
        Y = r * 0.2839 + g * 0.6684 + b * 0.0477
        Z = r * 0.0001 + g * 0.0723 + b * 0.9860
        total = X + Y + Z
        return (round(X / total, 4), round(Y / total, 4)) if total > 0 else (0.3127, 0.3290)

    def apply_to_lights(self, rgb):
        x, y = self.rgb_to_hue_xy(*rgb)
        for light_id in self.TARGET_LIGHT_IDS:
            try:
                url = f"http://{self.HUE_IP}/api/{self.HUE_USERNAME}/lights/{light_id}/state"
                data = {"on": True, "xy": [x, y], "bri": 254, "transitiontime": 10}
                requests.put(url, json=data, timeout=5)
            except:
                pass

    def sync(self):
        color = self.get_spotify_color_from_api()
        if color:
            if color != self.last_color:
                print(f"🎨 Mode PAUSE → Couleur Spotify : {color}", flush=True)
            self.last_color = color
            self.apply_to_lights(color)

    def sync_static_pause_color(self):
        """Appel unique pour appliquer la couleur actuelle une seule fois (quand musique en pause)"""
        color = self.get_spotify_color_from_api()
        if color:
            print(f"🎨 Mode PAUSE → Couleur Spotify : {color} (pause)", flush=True)
            self.apply_to_lights(color)

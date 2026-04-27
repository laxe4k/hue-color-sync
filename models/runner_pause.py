#!/usr/bin/env python3
"""
Script Hue Color Sync - Mode PAUSE : applique couleur API sur TOUTES les lumières (hors prises)
"""

import requests
import urllib3
import sys
import json
import time
import os

# Désactiver les warnings SSL pour le certificat auto-signé du Hue Bridge
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class HueColorSyncAPI:
    def __init__(self):
        self.HUE_IP, self.HUE_USERNAME = self.load_config()
        self.is_bridge_pro = False
        self.bridge_model = "unknown"
        self.scheme = "http"  # Sera mis à jour par verify_bridge_connection
        self.API_URL = os.getenv("API_URL", "http://192.168.1.9:8765/infos")
        self.BRIGHTNESS = max(0.0, min(100.0, float(os.getenv("HUE_BRIGHTNESS", "100"))))
        self.verify_bridge_connection()
        self.TARGET_LIGHT_IDS = self.get_all_light_ids_excluding_plugs()
        self.last_color = None  # Pour éviter les logs inutiles

    def load_config(self):
        """Charge la config depuis env ou fichier - PAS d'auto-config ici"""
        # 1) Variables d'environnement
        ip = os.getenv("HUE_BRIDGE_IP")
        user = os.getenv("HUE_USERNAME")
        if ip and user:
            return ip, user

        # 2) Fichier de config (chemin via HUE_CONFIG_FILE, ou fallback relatif)
        config_file = os.getenv("HUE_CONFIG_FILE", "config/hue_config.json")
        try:
            with open(config_file, "r") as f:
                data = json.load(f)
            ip = data.get("hue_bridge_ip")
            user = data.get("hue_username")
            if ip and user:
                return ip, user
        except Exception:
            pass

        # 3) Erreur si rien trouvé
        raise RuntimeError("Configuration Hue introuvable")

    def verify_bridge_connection(self):
        # Essayer HTTP puis HTTPS
        for scheme in ["http", "https"]:
            try:
                url = f"{scheme}://{self.HUE_IP}/api/{self.HUE_USERNAME}/config"
                r = requests.get(url, timeout=5, verify=False)
                if r.status_code == 200:
                    config = r.json()
                    self.bridge_model = config.get("modelid", "unknown")
                    self.scheme = scheme
                    # BSB002 = Bridge Pro, BSB003 = Bridge v3 (aussi pro)
                    self.is_bridge_pro = self.bridge_model in ["BSB002", "BSB003"]
                    # API v2 requiert HTTPS pour les PUT
                    if self.is_bridge_pro:
                        self.scheme = "https"
                        print(
                            f"✅ Hue Bridge Pro détecté (modèle: {self.bridge_model}, HTTPS pour API v2)",
                            flush=True,
                        )
                    else:
                        print(
                            f"✅ Hue Bridge Standard détecté (modèle: {self.bridge_model}, {scheme.upper()})",
                            flush=True,
                        )
                    return
            except Exception:
                continue
        raise Exception("Impossible de se connecter au pont Hue")

    def get_all_light_ids_excluding_plugs(self):
        try:
            # Essayer d'abord l'API v2 pour Bridge Pro
            if self.is_bridge_pro:
                url_v2 = f"{self.scheme}://{self.HUE_IP}/clip/v2/resource/light"
                headers = {"hue-application-key": self.HUE_USERNAME}
                try:
                    r = requests.get(url_v2, headers=headers, timeout=5, verify=False)
                    if r.status_code == 200:
                        lights_data = r.json()
                        if "data" in lights_data:
                            light_ids = []
                            for light in lights_data["data"]:
                                # Dans l'API v2, vérifier l'archetype ou le product_data
                                archetype = (
                                    light.get("metadata", {})
                                    .get("archetype", "")
                                    .lower()
                                )
                                if "plug" not in archetype:
                                    light_ids.append(light.get("id"))
                            if light_ids:
                                print(
                                    f"✅ Lumières trouvées via API v2: {len(light_ids)}",
                                    flush=True,
                                )
                                return light_ids
                except Exception as e_v2:
                    print(f"⚠️ API v2 échouée, tentative API v1: {e_v2}", flush=True)

            # Fallback API v1
            url = f"{self.scheme}://{self.HUE_IP}/api/{self.HUE_USERNAME}/lights"
            r = requests.get(url, timeout=5, verify=False)
            r.raise_for_status()
            lights = r.json()
            return [
                light_id
                for light_id, info in lights.items()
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
        return (
            (round(X / total, 4), round(Y / total, 4))
            if total > 0
            else (0.3127, 0.3290)
        )

    def apply_to_lights(self, rgb):
        x, y = self.rgb_to_hue_xy(*rgb)
        for light_id in self.TARGET_LIGHT_IDS:
            try:
                # Essayer d'abord l'API v2 pour Bridge Pro
                if self.is_bridge_pro:
                    url_v2 = f"{self.scheme}://{self.HUE_IP}/clip/v2/resource/light/{light_id}"
                    headers = {"hue-application-key": self.HUE_USERNAME}
                    data_v2 = {
                        "on": {"on": True},
                        "color": {"xy": {"x": x, "y": y}},
                        "dimming": {"brightness": self.BRIGHTNESS},
                        "dynamics": {"duration": 1000},  # 1 seconde en ms
                    }
                    try:
                        res = requests.put(
                            url_v2,
                            headers=headers,
                            json=data_v2,
                            timeout=5,
                            verify=False,
                        )
                        if res.status_code in [200, 207]:
                            continue
                    except Exception:
                        pass

                # Fallback API v1
                url = f"{self.scheme}://{self.HUE_IP}/api/{self.HUE_USERNAME}/lights/{light_id}/state"
                data = {"on": True, "xy": [x, y], "bri": max(1, round(self.BRIGHTNESS / 100 * 254)), "transitiontime": 10}
                requests.put(url, json=data, timeout=5, verify=False)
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

    def _extract_rgb_from_infos(self, infos):
        try:
            c = (infos or {}).get("color") or (infos or {}).get("track", {}).get(
                "color"
            )
            if not isinstance(c, dict):
                return None
            r, g, b = c.get("r"), c.get("g"), c.get("b")
            if r is None or g is None or b is None:
                return None
            return int(r), int(g), int(b)
        except Exception:
            return None

    def sync_with_infos(self, infos):
        rgb = self._extract_rgb_from_infos(infos)
        if not rgb:
            return
        try:
            # Toujours appliquer pour rallumer si éteint; limiter le log.
            if getattr(self, "last_color", None) != rgb:
                print(f"🎨 Mode PAUSE → Couleur Spotify : {rgb}", flush=True)
            self.apply_to_lights(rgb)
            self.last_color = rgb
        except Exception:
            pass

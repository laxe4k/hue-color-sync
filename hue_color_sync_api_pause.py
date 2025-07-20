#!/usr/bin/env python3
"""
Script Hue Color Sync - Auto config + détection des vraies lumières (hors prises)
"""

import requests
import sys
import json
import time


class HueColorSyncAPI:
    def __init__(self):
        """Initialise avec config + détection des lumières uniquement"""
        self.HUE_IP, self.HUE_USERNAME = self.load_or_create_config()
        self.API_URL = "http://private.laxe4k.com:8765/infos"
        self.verify_bridge_connection()
        self.TARGET_LIGHT_IDS = self.get_all_light_ids_excluding_plugs()

    def load_or_create_config(self):
        try:
            with open("hue_config.json", "r") as f:
                config = json.load(f)
            print("✅ Config chargée depuis hue_config.json", flush=True)
            return config["hue_bridge_ip"], config["hue_username"]
        except Exception as e:
            print(f"⚠️ Config manquante ou invalide: {e}", flush=True)
            return self.auto_configure()

    def auto_configure(self):
        bridge_ip = self.find_hue_bridge()
        if not bridge_ip:
            bridge_ip = input("🔧 Entrez l'IP du pont Hue: ").strip()
            if not bridge_ip:
                print("❌ IP obligatoire", flush=True)
                sys.exit(1)
        username = self.create_hue_user(bridge_ip)
        if not username:
            print("❌ Impossible de créer un utilisateur", flush=True)
            sys.exit(1)
        self.save_config(bridge_ip, username)
        return bridge_ip, username

    def find_hue_bridge(self):
        try:
            response = requests.get("https://discovery.meethue.com/", timeout=10)
            bridges = response.json()
            if bridges:
                return bridges[0]["internalipaddress"]
        except:
            pass
        return None

    def create_hue_user(self, bridge_ip):
        print("⚠️ Appuie sur le bouton du pont Hue ! Tu as 30 sec...", flush=True)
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
                    continue
            except:
                pass
        return None

    def save_config(self, ip, username):
        try:
            with open("hue_config.json", "w") as f:
                json.dump({"hue_bridge_ip": ip, "hue_username": username}, f, indent=2)
            print("💾 Config enregistrée dans hue_config.json", flush=True)
        except Exception as e:
            print(f"❌ Sauvegarde échouée: {e}", flush=True)

    def verify_bridge_connection(self):
        try:
            url = f"http://{self.HUE_IP}/api/{self.HUE_USERNAME}/config"
            r = requests.get(url, timeout=5)
            if r.status_code != 200:
                raise Exception(f"Code HTTP: {r.status_code}")
        except Exception as e:
            print(f"❌ Pont Hue non joignable: {e}", flush=True)
            sys.exit(1)

    def get_all_light_ids_excluding_plugs(self):
        """Récupère les IDs des vraies lumières (exclut les prises)"""
        try:
            url = f"http://{self.HUE_IP}/api/{self.HUE_USERNAME}/lights"
            response = requests.get(url, timeout=5)
            response.raise_for_status()
            lights = response.json()

            id_list = []
            print("🔎 Appareils détectés :", flush=True)
            for light_id, light_info in lights.items():
                name = light_info.get("name", f"Lumière {light_id}")
                type_ = light_info.get("type", "").lower()
                is_on = light_info.get("state", {}).get("on", False)
                tag = "#prise" if "plug" in type_ or "on/off" in type_ else "#lumière"
                status = "🟢 ON" if is_on else "🔴 OFF"
                print(
                    f"  - {name} (ID: {light_id}) {status} [{light_info.get('type', '?')}] {tag}",
                    flush=True,
                )

                if tag == "#lumière":
                    id_list.append(light_id)

            if not id_list:
                print("❌ Aucune lumière valide trouvée", flush=True)
                sys.exit(1)

            print(f"📋 Lumières ciblées : {id_list}", flush=True)
            return id_list
        except Exception as e:
            print(f"❌ Erreur récupération des lumières : {e}", flush=True)
            sys.exit(1)

    def get_spotify_color_from_api(self):
        try:
            print("🌐 Récupération couleur via API...", flush=True)
            r = requests.get(self.API_URL, timeout=30)
            if r.status_code == 200:
                d = r.json()
                if d["status"] == "success":
                    color = (d["color"]["r"], d["color"]["g"], d["color"]["b"])
                    print(f"✅ Couleur API reçue: RGB{color}", flush=True)
                    return color
        except Exception as e:
            print(f"❌ Erreur API: {e}", flush=True)
        fallback = (83, 172, 106)
        print(f"🔄 Fallback couleur: RGB{fallback}", flush=True)
        return fallback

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
        print(f"🔧 RGB({rgb[0]},{rgb[1]},{rgb[2]}) → xy({x:.4f}, {y:.4f})", flush=True)
        success = 0
        for light_id in self.TARGET_LIGHT_IDS:
            try:
                url = f"http://{self.HUE_IP}/api/{self.HUE_USERNAME}/lights/{light_id}/state"
                data = {"on": True, "xy": [x, y], "bri": 254, "transitiontime": 10}
                r = requests.put(url, json=data, timeout=5)
                if r.status_code == 200:
                    print(f"✅ Lumière {light_id} mise à jour", flush=True)
                    success += 1
                else:
                    print(f"❌ Échec lumière {light_id}: {r.status_code}", flush=True)
            except Exception as e:
                print(f"❌ Erreur lumière {light_id}: {e}", flush=True)
        return success

    def sync(self):
        print("🎵 Sync Hue Color (Mode API)", flush=True)
        color = self.get_spotify_color_from_api()
        count = self.apply_to_lights(color)
        total = len(self.TARGET_LIGHT_IDS)
        if count == total:
            print("🎉 Toutes les lumières synchronisées !", flush=True)
        elif count > 0:
            print(f"⚠️ {count}/{total} lumières mises à jour", flush=True)
        else:
            print("❌ Aucune lumière synchronisée", flush=True)


def main():
    print("=" * 55)
    print("🎵 HUE COLOR SYNC - LUMIÈRES UNIQUEMENT")
    print("=" * 55)
    try:
        hue = HueColorSyncAPI()
        hue.sync()
    except Exception as e:
        print(f"❌ ERREUR GLOBALE: {e}", flush=True)


if __name__ == "__main__":
    main()

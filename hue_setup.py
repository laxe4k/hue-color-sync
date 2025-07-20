#!/usr/bin/env python3
"""Script de configuration pour Philips Hue avec sauvegarde complète"""

import requests
import json
import time
import sys


def find_hue_bridge():
    print("🔍 Recherche du pont Philips Hue...")
    try:
        response = requests.get("https://discovery.meethue.com/", timeout=10)
        response.raise_for_status()
        bridges = response.json()
        if bridges:
            print(f"✅ Pont trouvé : {bridges[0]['internalipaddress']}")
            return bridges[0]["internalipaddress"]
        else:
            print("❌ Aucun pont Hue trouvé via le service de découverte")
            return None
    except Exception as e:
        print(f"❌ Erreur lors de la recherche: {e}")
        return None


def create_hue_user(bridge_ip):
    print(f"\n🔗 Connexion au pont Hue: {bridge_ip}")
    print("⚠️  Appuie sur le bouton du pont Hue MAINTENANT (30 sec)...")
    url = f"http://{bridge_ip}/api"
    data = {"devicetype": "spotify_color_sync#script"}
    for attempt in range(30):
        try:
            response = requests.post(url, json=data, timeout=5)
            result = response.json()
            if isinstance(result, list) and "success" in result[0]:
                username = result[0]["success"]["username"]
                print(f"✅ Utilisateur créé: {username}")
                return username
            elif result[0].get("error", {}).get("type") == 101:
                time.sleep(1)
                continue
        except Exception:
            time.sleep(1)
    print("⏰ Timeout : Bouton non pressé")
    return None


def fetch_lights(bridge_ip, username):
    url = f"http://{bridge_ip}/api/{username}/lights"
    try:
        response = requests.get(url, timeout=5)
        response.raise_for_status()
        return response.json()
    except Exception as e:
        print(f"❌ Erreur récupération des lumières : {e}")
        return None


def categorize_device(light_info):
    type_ = light_info.get("type", "").lower()
    if "plug" in type_ or "on/off" in type_:
        return "plug"
    return "light"


def build_device_list(lights_json):
    devices = []
    for light_id, info in lights_json.items():
        device = {
            "id": light_id,
            "name": info.get("name", f"Lumière {light_id}"),
            "type": info.get("type", "Inconnu"),
            "on": info.get("state", {}).get("on", False),
            "category": categorize_device(info),
        }
        devices.append(device)
    return devices


def save_config(bridge_ip, username, lights_json):
    try:
        config = {
            "hue_bridge_ip": bridge_ip,
            "hue_username": username,
            "devices": build_device_list(lights_json),
        }
        with open("hue_config.json", "w") as f:
            json.dump(config, f, indent=2)
        print("💾 Configuration sauvegardée dans hue_config.json")
        return True
    except Exception as e:
        print(f"❌ Erreur lors de la sauvegarde: {e}")
        return False


def load_config():
    try:
        with open("hue_config.json", "r") as f:
            config = json.load(f)
        return config.get("hue_bridge_ip"), config.get("hue_username")
    except:
        return None, None


def main():
    print("🏠 Configuration Philips Hue pour Spotify Color Sync")
    print("=" * 50)

    bridge_ip, username = load_config()
    if bridge_ip and username:
        print(f"📋 Config trouvée : IP={bridge_ip}, Utilisateur={username}")
        retry = input("↩️  Reconfigurer ? (y/N): ").strip().lower()
        if retry not in ("y", "yes"):
            print("✅ Config conservée.")
            return

    bridge_ip = find_hue_bridge() or input("🔧 IP manuelle : ").strip()
    if not bridge_ip:
        print("❌ IP du pont requise")
        sys.exit(1)

    username = create_hue_user(bridge_ip)
    if not username:
        print("❌ Impossible de créer l’utilisateur")
        sys.exit(1)

    lights_json = fetch_lights(bridge_ip, username)
    if lights_json:
        save_config(bridge_ip, username, lights_json)
        print("🎉 Configuration complète enregistrée !")
    else:
        print("❌ Échec récupération lumières")
        sys.exit(1)


if __name__ == "__main__":
    main()

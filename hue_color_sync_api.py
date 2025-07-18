#!/usr/bin/env python3
"""
Script Hue Color Sync - Version HOME ASSISTANT avec API
Récupère les vraies couleurs via l'API locale
"""

import requests
import sys
import os

class HueColorSyncAPI:
    def __init__(self):
        """Initialise le synchroniseur avec API"""
        self.HUE_IP = "192.168.1.6"
        self.HUE_USERNAME = "NokYvRWcoV8XBSpc9kAtHmNl6FzFNW99G8Yyypcm"
        self.TARGET_LIGHT_IDS = ["4", "8"]
        # self.TARGET_LIGHT_IDS = ["2", "3", "4", "7", "8", "9", "10"]
        self.API_URL = "http://192.168.1.9:8765/color"  # API locale
    
    def get_spotify_color_from_api(self):
        """Récupère la couleur via l'API locale"""
        try:
            print("🌐 Récupération couleur via API...", flush=True)
            response = requests.get(self.API_URL, timeout=30)
            
            if response.status_code == 200:
                data = response.json()
                if data["status"] == "success":
                    color = (data["color"]["r"], data["color"]["g"], data["color"]["b"])
                    print(f"✅ Couleur API reçue: RGB{color}", flush=True)
                    return color
                else:
                    print(f"❌ Erreur API: {data.get('error', 'Inconnue')}", flush=True)
            else:
                print(f"❌ Erreur HTTP API: {response.status_code}", flush=True)
                
        except Exception as e:
            print(f"❌ Erreur connexion API: {e}", flush=True)
        
        # Fallback : couleur Spotify par défaut #53ac6a
        fallback_color_hex = "53ac6a"  # Couleur par défaut
        fallback_color = tuple(int(fallback_color_hex[i:i+2], 16) for i in (0, 2, 4))
        fallback_color = (fallback_color[0], fallback_color[1], fallback_color[2])
        print(f"🔄 Couleur fallback: RGB{fallback_color}", flush=True)
        return fallback_color
    
    def rgb_to_hue_xy(self, r, g, b):
        """Convertit RGB en coordonnées Hue XY"""
        r, g, b = r / 255.0, g / 255.0, b / 255.0
        
        def gamma_correct(c):
            return pow((c + 0.055) / 1.055, 2.4) if c > 0.04045 else c / 12.92
        
        r_gamma = gamma_correct(r)
        g_gamma = gamma_correct(g)
        b_gamma = gamma_correct(b)
        
        X = r_gamma * 0.664511 + g_gamma * 0.154324 + b_gamma * 0.162028
        Y = r_gamma * 0.283881 + g_gamma * 0.668433 + b_gamma * 0.047685
        Z = r_gamma * 0.000088 + g_gamma * 0.072310 + b_gamma * 0.986039
        
        total = X + Y + Z
        if total > 0.0001:
            x = X / total
            y = Y / total
        else:
            x, y = 0.3127, 0.3290
        
        x = max(0.0, min(1.0, x))
        y = max(0.0, min(1.0, y))
        
        return x, y
    
    def apply_to_lights(self, rgb_color):
        """Applique la couleur aux lumières Hue"""
        r, g, b = rgb_color
        x, y = self.rgb_to_hue_xy(r, g, b)
        
        print(f"🔧 Conversion Hue: RGB({r},{g},{b}) → xy({x:.3f},{y:.3f})", flush=True)
        
        success_count = 0
        for light_id in self.TARGET_LIGHT_IDS:
            try:
                transition_seconds : int = 1  # Durée de transition en secondes
                url = f"http://{self.HUE_IP}/api/{self.HUE_USERNAME}/lights/{light_id}/state"
                data = {
                    "on": True,
                    "xy": [x, y],
                    "bri": 254,
                    "transitiontime": int(transition_seconds * 10)  # En dixièmes de seconde
                }
                
                response = requests.put(url, json=data, timeout=10)
                if response.status_code == 200:
                    print(f"✅ Lumiere {light_id} mise a jour", flush=True)
                    success_count += 1
                else:
                    print(f"❌ Erreur lumiere {light_id}: {response.status_code}", flush=True)
                    
            except Exception as e:
                print(f"❌ Erreur lumiere {light_id}: {e}", flush=True)
        
        return success_count
    
    def sync(self):
        """Processus de synchronisation"""
        print("🎵 Synchronisation Hue Color - API Mode", flush=True)
        
        # Récupérer la vraie couleur via API
        color = self.get_spotify_color_from_api()
        
        # Appliquer aux lumières
        success_count = self.apply_to_lights(color)
        
        # Résultat
        total_lights = len(self.TARGET_LIGHT_IDS)
        if success_count == total_lights:
            print(f"🎉 SUCCES: {success_count}/{total_lights} lumieres synchronisees", flush=True)
            return True
        elif success_count > 0:
            print(f"⚠️ PARTIEL: {success_count}/{total_lights} lumieres synchronisees", flush=True)
            return True
        else:
            print(f"❌ ECHEC: Aucune lumiere synchronisee", flush=True)
            return False

def main():
    """Fonction principale"""
    print("=" * 55, flush=True)
    print("🎵 HUE COLOR SYNC - HOME ASSISTANT API", flush=True)
    print("=" * 55, flush=True)
    
    try:
        syncer = HueColorSyncAPI()
        result = syncer.sync()
        
        if result:
            print("🎉 Synchronisation terminee!", flush=True)
        else:
            print("❌ Echec de la synchronisation", flush=True)
            
    except Exception as e:
        print(f"❌ ERREUR: {e}", flush=True)

if __name__ == "__main__":
    main()

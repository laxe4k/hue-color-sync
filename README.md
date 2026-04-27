# 🎵 Hue Color Sync

Synchronisez vos lumières Philips Hue avec les couleurs de votre musique Spotify en temps réel. Compatible avec tous les Hue Bridge (Standard, Pro, v3).

## ✨ Fonctionnalités

- 🎨 **Synchronisation couleur** en temps réel avec Spotify
- 🌉 **Auto-configuration** du Hue Bridge au premier lancement
- 🔒 **Support HTTPS** pour les Bridge Pro/v3 (BSB002, BSB003)
- 🏠 **Intégration Home Assistant** pour le contrôle des modes
- 🐳 **Docker ready** avec support des volumes

## 🚀 Modes de fonctionnement

| Mode | Description | Comportement en pause |
|------|-------------|----------------------|
| **NORMAL** | Lumières sélectionnées uniquement | Active la scène configurée |
| **PAUSE** | Toutes les lumières (hors prises) | Maintient la dernière couleur |

Les modes sont contrôlés via Home Assistant :
- `input_boolean.spotify_color_sync` → Mode NORMAL
- `input_boolean.spotify_color_sync_pause` → Mode PAUSE

## 📦 Installation

### Prérequis

- Python 3.10+
- Philips Hue Bridge (Standard, Pro ou v3)
- Home Assistant (pour le contrôle des modes)
- Compte [MelodyHue](https://melodyhue.com) pour l'API couleur

### Installation locale

```bash
git clone https://github.com/laxe4k/hue-color-sync.git
cd hue-color-sync
pip install -r requirements.txt
```

## ⚙️ Configuration

### Variables d'environnement

Créez un fichier `.env` à la racine :

```env
# Home Assistant
HA_URL=http://192.168.1.3:8123
HA_TOKEN=votre_token_ha_longue_duree

# API Couleur (MelodyHue)
API_URL=https://melodyhue.com/developer/api/VOTRE_CLE/infos

# Hue Bridge (optionnel - auto-détecté sinon)
HUE_BRIDGE_IP=192.168.1.6

# Mode NORMAL - Lumières cibles (obligatoire pour ce mode)
HUE_LIGHT_NAMES=Lumière salon, Lumière chambre, Lumière bureau

# Scène à activer en pause (optionnel, défaut: "streaming")
HUE_SCENE_NAME=streaming
# Laisser vide pour ne rien faire en pause :
# HUE_SCENE_NAME=

# Luminosité des lumières (0-100, défaut: 100)
HUE_BRIGHTNESS=100

```

### Configuration Hue Bridge

Au premier lancement, si aucune configuration n'existe :

1. Le script recherche automatiquement le Bridge sur le réseau
2. Vous avez 30 secondes pour appuyer sur le bouton du Bridge
3. La configuration est sauvegardée dans `config/hue_config.json`

```json
{
  "hue_bridge_ip": "192.168.1.6",
  "hue_username": "gJxkz...FgI"
}
```

## ▶️ Utilisation

### Lancement local

```bash
python main.py
```

### Avec Docker Compose

```yaml
services:
  hue-color-sync:
    image: ghcr.io/laxe4k/hue-color-sync:latest
    container_name: hue-color-sync
    restart: unless-stopped
    environment:
      HA_URL: "http://192.168.1.3:8123"
      HA_TOKEN: "votre_token_ha"
      API_URL: "https://melodyhue.com/developer/api/VOTRE_CLE/infos"
      HUE_BRIDGE_IP: "192.168.1.6"
      HUE_LIGHT_NAMES: "Lumière salon, Lumière chambre"
      HUE_SCENE_NAME: "streaming"
      HUE_BRIGHTNESS: "100"
    volumes:
      - ./config:/config
```

```bash
docker compose up -d
```

## 🏠 Configuration Home Assistant

Ajoutez ces helpers dans Home Assistant :

```yaml
# configuration.yaml ou via l'UI
input_boolean:
  spotify_color_sync:
    name: "Spotify Color Sync"
    icon: mdi:palette
  spotify_color_sync_pause:
    name: "Spotify Color Sync (Pause)"
    icon: mdi:palette-outline
```

### Exemple d'automatisation

```yaml
automation:
  - alias: "Activer sync couleur quand Spotify joue"
    trigger:
      - platform: state
        entity_id: media_player.spotify
        to: "playing"
    action:
      - service: input_boolean.turn_on
        target:
          entity_id: input_boolean.spotify_color_sync
```

## 🔧 Bridges supportés

| Modèle | Model ID | Protocole | API |
|--------|----------|-----------|-----|
| Bridge Standard | BSB001 | HTTP | v1 |
| Bridge Pro | BSB002 | HTTPS | v2 |
| Bridge v3 | BSB003 | HTTPS | v2 |

Le script détecte automatiquement le type de Bridge et utilise le bon protocole.

## 📁 Structure du projet

```
hue-color-sync/
├── main.py              # Point d'entrée principal
├── models/
│   ├── runner_normal.py # Mode NORMAL
│   └── runner_pause.py  # Mode PAUSE
├── config/
│   └── hue_config.json  # Configuration Hue (généré)
├── .env                 # Variables d'environnement
├── docker-compose.yml
├── Dockerfile
└── requirements.txt
```

## 🧪 Test de connexion

```bash
python test_hue.py
```

Ce script :
- Vérifie la connexion au Bridge
- Liste les lumières disponibles
- Teste l'application d'une couleur

## 🐛 Dépannage

### Erreur SSL Certificate

Le Bridge Pro/v3 utilise un certificat auto-signé. Le script désactive automatiquement la vérification SSL pour les requêtes vers le Bridge.

### "Configuration Hue introuvable"

1. Vérifiez que `HUE_BRIDGE_IP` est correct dans `.env`
2. Ou supprimez `config/hue_config.json` pour relancer l'auto-configuration
3. Appuyez sur le bouton du Bridge dans les 30 secondes

### Les lumières ne changent pas de couleur

1. Vérifiez que `HUE_LIGHT_NAMES` contient les noms exacts de vos lumières
2. Vérifiez que les lumières supportent les couleurs (pas des ampoules blanches)
3. Consultez les logs pour voir les erreurs API

## 📄 Licence

MIT - Voir [LICENSE](LICENSE)

## 🙏 Crédits

- [Philips Hue API](https://developers.meethue.com/)
- [MelodyHue](https://melodyhue.com) pour l'API d'analyse couleur Spotify

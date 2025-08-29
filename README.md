# 🎵 Hue Color Sync – Philips Hue + API Couleur

Synchronisez vos lumières Philips Hue avec une couleur dynamique récupérée via une API (ex: analyse Spotify). Orchestration en continu via Home Assistant pour activer les modes.

---

## 🚀 Modes

- 🎯 Mode NORMAL: applique la couleur Spotify sur une sélection de lumières.
- ⏸ Mode PAUSE: applique la couleur Spotify à toutes les lumières (hors prises).

Le choix du mode est contrôlé par deux entités Home Assistant:
- input_boolean.spotify_color_sync (mode NORMAL)
- input_boolean.spotify_color_sync_pause (mode PAUSE)

---

## ⚙️ Fonctionnement

1) Récupère la couleur via l’API d’infos:
```json
{
  "status": "success",
  "color": { "r": 255, "g": 128, "b": 64 }
}
```
2) Convertit RGB → coordonnées xy Hue
3) Applique la couleur aux lumières cibles
4) En pause: NORMAL active la scène "streaming", PAUSE applique la dernière couleur

---

## 📦 Installation (local)

```bash
pip install -r requirements.txt
python hue_setup.py   # génère hue_config.json (pont + utilisateur)
python test_hue.py    # test connexion & couleur
```

---

## ▶️ Lancement (local)

```bash
python main.py
```

- Le script lit HA_URL, HA_TOKEN et API_URL depuis .env
- Les modes sont pilotés par Home Assistant (voir ci-dessus)

Fichier .env attendu:
```env
HA_URL=http://192.168.1.3:8123
HA_TOKEN=...token_long_vécu_HA...
API_URL=http://192.168.1.9:8765/infos
```

---

## 🐳 Docker / Compose

Deux options pour fournir la configuration Hue au conteneur.

Option A – Monter un dossier et définir HUE_CONFIG_FILE (recommandé):
```yaml
version: '3.8'
services:
  hue-color-sync:
    image: ghcr.io/laxe4k/hue-color-sync:latest
    container_name: hue-color-sync
    restart: unless-stopped
    environment:
      - HA_URL=http://192.168.1.3:8123
      - HA_TOKEN=REPLACE_WITH_HA_LONG_LIVED_TOKEN
      - API_URL=http://192.168.1.9:8765/infos
      - HUE_CONFIG_FILE=/config/hue_config.json
    volumes:
      - /srv/hue-color-sync:/config:rw
```

Option B – Monter directement le fichier (si l’image ne supporte pas HUE_CONFIG_FILE):
```yaml
version: '3.8'
services:
  hue-color-sync:
    image: ghcr.io/laxe4k/hue-color-sync:latest
    container_name: hue-color-sync
    restart: unless-stopped
    environment:
      - HA_URL=http://192.168.1.3:8123
      - HA_TOKEN=REPLACE_WITH_HA_LONG_LIVED_TOKEN
      - API_URL=http://192.168.1.9:8765/infos
    volumes:
      - /srv/hue-color-sync/hue_config.json:/app/hue_config.json:rw
```

Notes:
- Si la source du bind n’existe pas, Docker crée un dossier. Crée le fichier/dossier côté host avant de démarrer.
- Windows (PowerShell) exemple dossier: `C:\srv\hue-color-sync:/config` et `HUE_CONFIG_FILE=/config/hue_config.json`.

Commandes utiles:
- Arrêter: `docker compose stop`
- Supprimer stack: `docker compose down -v --remove-orphans`

---

## 🔐 Fichiers de configuration

- `hue_config.json` (généré par hue_setup.py):
```json
{
  "hue_bridge_ip": "192.168.1.X",
  "hue_username": "gJxkz...FgI"
}
```
- `.env`: contient HA_URL, HA_TOKEN et API_URL (ne pas committer)

---

## 🧪 Diagnostic

```bash
python test_hue.py
```
- Liste les lumières et pousse une couleur de test

---

## 📁 Arborescence

```
.
├── main.py
├── hue_setup.py
├── test_hue.py
├── requirements.txt
└── Dockerfile
```

---

## ✨ TODO

- [ ] Détection automatique du type de lumière en mode NORMAL
- [ ] Rafraîchissement continu configurable
- [ ] Support multi-profils d’API

---

## 📄 Licence

MIT – Voir `LICENSE`.
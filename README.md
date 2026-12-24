# 🎵 Hue Color Sync

Synchronise vos lumières Philips Hue avec les couleurs de la musique en cours. Écrit en Rust, avec une interface web intégrée.

## Fonctionnalités

- Musique lue depuis un **lien public [Cider](https://cider.sh)** (`/api/v2/link/public/…`) ou depuis [MelodyHue](https://melodyhue.com) ; le format est reconnu automatiquement
- **Interface web** : morceau en cours, mode, lumières, luminosité, scène et connexions
- **Appairage du pont Hue** depuis l'interface
- **Home Assistant** facultatif pour piloter les modes

## Modes

| Mode | Lumières | Quand la musique est en pause |
|------|----------|-------------------------------|
| **Arrêt** | Aucune | Rien |
| **Normal** | Celles que vous choisissez | Active la scène choisie, sinon la couleur par défaut |
| **Continu** (PAUSE) | Toutes, sauf les prises | Couleur par défaut |
| **Home Assistant** | Selon vos interrupteurs | Selon vos interrupteurs |

Avec Home Assistant, `input_boolean.musique_color_sync` active le mode Normal et `input_boolean.musique_color_sync_pause` le mode Continu, qui est prioritaire. L'application crée ces interrupteurs s'ils n'existent pas ; le jeton doit pour cela venir d'un compte administrateur. C'est le mode par défaut si `HA_URL` et `HA_TOKEN` sont définis ; sinon, l'application démarre à l'arrêt.

## Installation

### Coolify

1. Créez une application depuis ce dépôt avec le type de build **Docker Compose**.
2. Dans **Environment Variables**, renseignez `UI_PASSWORD` ; le déploiement est bloqué sans lui.
3. Dans **Domains**, choisissez le service `hue-color-sync` et indiquez `https://hue.exemple.com:8080`. Le `:8080` désigne le port du conteneur ; le site reste sur `https://hue.exemple.com`.

La configuration est conservée dans `/srv/hue-color-sync` sur le serveur, qui doit pouvoir joindre le pont Hue sur le réseau. L'état de l'application est vérifié toutes les 30 secondes.

### Docker sans Coolify

Le `docker-compose.yml` ne publie aucun port. Sans proxy, lancez plutôt l'image directement :

```bash
docker build -t hue-color-sync .
docker run -d --name hue-color-sync --restart unless-stopped \
  -p 8080:8080 -e UI_PASSWORD=choisissez-un-mot-de-passe \
  -v /srv/hue-color-sync:/config hue-color-sync
```

### En local

Il faut [Rust](https://rustup.rs) 1.88 ou plus récent.

```bash
cargo run --release
```

L'interface est sur <http://127.0.0.1:8787>, accessible uniquement depuis cette machine.

## Premier lancement

1. Ouvrez l'interface et collez votre lien dans **Connexions**.
2. Dans **Appairer le pont Hue**, lancez l'appairage puis appuyez sur le bouton du pont. Un `hue_config.json` existant est réutilisé tel quel.
3. Choisissez vos lumières et un mode.

## Configuration

Tout se règle dans l'interface. Les variables d'environnement (ou un fichier `.env`) fournissent les valeurs par défaut. Un réglage modifié dans l'interface est enregistré dans `settings.json`, à côté de `hue_config.json`, et **l'emporte sur la variable** ; supprimez ce fichier pour revenir aux variables.

| Variable | Rôle | Défaut |
|----------|------|--------|
| `API_URL` | Lien public Cider ou adresse MelodyHue | |
| `HUE_BRIDGE_IP` | Adresse du pont | détection automatique |
| `HUE_USERNAME` | Jeton du pont, utilisé si `HUE_BRIDGE_IP` est aussi défini | |
| `HUE_LIGHT_NAMES` | Lumières du mode Normal, séparées par des virgules | |
| `HUE_SCENE_NAME` | Scène en pause du mode Normal ; vide pour la couleur par défaut | `streaming` |
| `HUE_DEFAULT_COLOR` | Couleur en pause ou sans lecture | `#53ac6a` |
| `HUE_BRIGHTNESS` | Luminosité, de 1 à 100 | `100` |
| `HA_URL`, `HA_TOKEN` | Home Assistant | |
| `HUE_CONFIG_FILE` | Fichier du pont | `config/hue_config.json` |
| `BIND_ADDR` | Adresse d'écoute | `127.0.0.1:8787`, `0.0.0.0:8080` avec Docker |
| `UI_USER` | Utilisateur de l'interface, sans distinction de majuscules | `admin` |
| `UI_PASSWORD` | Mot de passe de l'interface, **obligatoire avec Docker** | aucun |

La session dure 30 jours et se ferme au redémarrage de l'application.

> **Sécurité** : l'application refuse de démarrer sans `UI_PASSWORD` si elle écoute sur le réseau. En local (`127.0.0.1`), il est facultatif. Le mot de passe circule en clair sur HTTP : si l'interface est accessible depuis Internet, placez-la derrière un proxy HTTPS. Les jetons sont enregistrés en clair dans le dossier de configuration.

### Couleur

La couleur est calculée à partir de la pochette, avec le même algorithme que [overlays-twitch](https://github.com/laxe4k/overlays-twitch) : couleur dominante, saturation renforcée, puis éclaircissement si elle est trop sombre. Si la pochette est inaccessible, la couleur donnée par l'API est utilisée.

Après 2,5 secondes de pause, ou si rien n'est en lecture, la couleur par défaut prend le relais.

## API

| Route | Rôle |
|-------|------|
| `POST /api/login` | Ouvre une session : `{"user": …, "password": …}` |
| `POST /api/logout` | Ferme la session |
| `GET /api/health` | Répond `ok`, pour le healthcheck |
| `GET /api/color` | Couleur en cours, lisible sans connexion |
| `GET /api/state` | Morceau, couleur appliquée, mode et erreurs |
| `GET /api/settings` | Réglages (le jeton n'est jamais renvoyé) |
| `PATCH /api/settings` | Modifie un ou plusieurs réglages |
| `GET /api/hue` | Lumières et scènes du pont |
| `POST /api/hue/pair` | Tente un appairage : `{"ip": null}` |

## Ponts pris en charge

Les ponts `BSB002` et `BSB003` utilisent l'API v2 en HTTPS ; les autres, dont le premier pont rond `BSB001`, l'API v1. Le certificat du pont étant auto-signé, il n'est pas vérifié.

## Développement

```bash
cargo test
cargo clippy --all-targets
```

`src/music.rs` lit l'API musicale, `src/color.rs` calcule la couleur de la pochette, `src/hue.rs` parle au pont, `src/engine.rs` contient la boucle de synchronisation, `src/ha.rs` lit et crée les interrupteurs Home Assistant, `src/auth.rs` gère les sessions, `src/web.rs` sert l'interface du dossier `web/`.

## Licence

MIT, voir [LICENSE](LICENSE).

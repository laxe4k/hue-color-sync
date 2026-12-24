//! Configuration : les variables d'environnement donnent les valeurs par défaut,
//! et `settings.json` ne contient que ce qui a été modifié dans l'interface.

use crate::color::Rgb;
use serde::{Deserialize, Serialize};
use std::{
    env, fs, io,
    path::{Path, PathBuf},
};

/// Le vert par défaut d'overlays-twitch.
const DEFAULT_COLOR: Rgb = Rgb(83, 172, 106);

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Control {
    /// Le mode est piloté par les `input_boolean` de Home Assistant.
    HomeAssistant,
    Off,
    Normal,
    Pause,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Settings {
    pub control: Control,
    pub api_url: String,
    pub brightness: f64,
    /// Noms des lumières pilotées en mode NORMAL.
    pub lights: Vec<String>,
    /// Identifiant ou nom de la scène activée en pause ; vide = aucune.
    pub scene: String,
    /// Couleur utilisée en pause et quand rien n'est en lecture.
    pub default_color: Rgb,
    pub ha_url: String,
    pub ha_token: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct HueCredentials {
    #[serde(rename = "hue_bridge_ip")]
    pub ip: String,
    #[serde(rename = "hue_username")]
    pub username: String,
}

/// Variable d'environnement non vide.
fn var(name: &str) -> Option<String> {
    env::var(name)
        .ok()
        .map(|v| v.trim().to_owned())
        .filter(|v| !v.is_empty())
}

fn split_names(raw: &str) -> Vec<String> {
    raw.split(',')
        .map(str::trim)
        .filter(|n| !n.is_empty())
        .map(str::to_owned)
        .collect()
}

pub fn hue_config_path() -> PathBuf {
    var("HUE_CONFIG_FILE")
        .unwrap_or_else(|| "config/hue_config.json".into())
        .into()
}

fn settings_path() -> PathBuf {
    hue_config_path().with_file_name("settings.json")
}

pub fn bridge_ip_hint() -> Option<String> {
    var("HUE_BRIDGE_IP")
}

pub struct Login {
    pub user: String,
    pub password: String,
}

/// Identifiants de l'interface ; `None` sans mot de passe défini.
pub fn ui_login() -> Option<Login> {
    let user = var("UI_USER").unwrap_or_else(|| "admin".into());
    var("UI_PASSWORD").map(|password| Login { user, password })
}

pub fn bind_address() -> String {
    var("BIND_ADDR").unwrap_or_else(|| "127.0.0.1:8787".into())
}

impl Settings {
    pub fn from_env() -> Self {
        let ha_url = var("HA_URL").unwrap_or_default();
        let ha_token = var("HA_TOKEN").unwrap_or_default();
        Self {
            control: if ha_url.is_empty() || ha_token.is_empty() {
                Control::Off
            } else {
                Control::HomeAssistant
            },
            api_url: var("API_URL").unwrap_or_default(),
            brightness: var("HUE_BRIGHTNESS")
                .and_then(|v| v.parse::<f64>().ok())
                .filter(|v| v.is_finite())
                .unwrap_or(100.0)
                .clamp(1.0, 100.0),
            lights: split_names(&env::var("HUE_LIGHT_NAMES").unwrap_or_default()),
            // Absente = "streaming" ; définie mais vide = aucune scène.
            scene: env::var("HUE_SCENE_NAME")
                .map_or_else(|_| "streaming".into(), |v| v.trim().to_owned()),
            default_color: var("HUE_DEFAULT_COLOR")
                .and_then(|v| Rgb::from_hex(&v))
                .unwrap_or(DEFAULT_COLOR),
            ha_url,
            ha_token,
        }
    }

    pub fn load() -> Result<Self, String> {
        let path = settings_path();
        let raw = match fs::read_to_string(&path) {
            Ok(raw) => raw,
            Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(Self::from_env()),
            Err(e) => return Err(format!("{} : {e}", path.display())),
        };
        let mut patch: serde_json::Value =
            serde_json::from_str(&raw).map_err(|e| format!("{} : {e}", path.display()))?;
        // Réglage de la première version de l'interface, depuis supprimé.
        if let Some(fields) = patch.as_object_mut() {
            fields.remove("color_source");
        }
        Self::from_env()
            .patched(&patch)
            .map_err(|e| format!("{} : {e}", path.display()))
    }

    /// Applique une modification partielle, puis valide le résultat.
    pub fn patched(&self, patch: &serde_json::Value) -> Result<Self, String> {
        let patch = patch.as_object().ok_or("un objet JSON est attendu")?;
        let mut merged = serde_json::to_value(self).map_err(|e| e.to_string())?;
        let fields = merged.as_object_mut().expect("Settings est un objet");
        for (key, value) in patch {
            match fields.get_mut(key) {
                Some(slot) => *slot = value.clone(),
                None => return Err(format!("réglage inconnu : {key}")),
            }
        }
        let next: Self = serde_json::from_value(merged).map_err(|e| e.to_string())?;
        next.validate()?;
        Ok(next)
    }

    fn validate(&self) -> Result<(), String> {
        if !(1.0..=100.0).contains(&self.brightness) {
            return Err("la luminosité doit être comprise entre 1 et 100".into());
        }
        for (label, url) in [
            ("de l'API musicale", &self.api_url),
            ("de Home Assistant", &self.ha_url),
        ] {
            let valid = url.is_empty()
                || reqwest::Url::parse(url).is_ok_and(|u| matches!(u.scheme(), "http" | "https"));
            if !valid {
                return Err(format!("l'adresse {label} doit commencer par http(s)://"));
            }
        }
        Ok(())
    }

    /// N'enregistre que les écarts, pour que l'environnement reste la référence.
    pub fn save(&self) -> io::Result<()> {
        let env = serde_json::to_value(Self::from_env())?;
        let mut current = serde_json::to_value(self)?;
        if let Some(fields) = current.as_object_mut() {
            fields.retain(|key, value| env.get(key) != Some(value));
        }
        write_private(&settings_path(), &serde_json::to_string_pretty(&current)?)
    }
}

impl HueCredentials {
    pub fn load() -> Option<Self> {
        if let (Some(ip), Some(username)) = (var("HUE_BRIDGE_IP"), var("HUE_USERNAME")) {
            return Some(Self { ip, username });
        }
        let raw = fs::read_to_string(hue_config_path()).ok()?;
        serde_json::from_str::<Self>(&raw)
            .ok()
            .filter(|c| !c.ip.is_empty() && !c.username.is_empty())
    }

    pub fn save(&self) -> io::Result<()> {
        write_private(&hue_config_path(), &serde_json::to_string_pretty(self)?)
    }
}

/// Écriture atomique, lisible par le seul propriétaire sous Unix (jetons en clair).
fn write_private(path: &Path, content: &str) -> io::Result<()> {
    use std::io::Write;
    if let Some(dir) = path.parent() {
        fs::create_dir_all(dir)?;
    }
    let tmp = path.with_extension("tmp");
    let mut options = fs::OpenOptions::new();
    options.write(true).create(true).truncate(true);
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
    let mut file = options.open(&tmp)?;
    file.write_all(content.as_bytes())?;
    file.sync_all()?;
    drop(file);
    fs::rename(tmp, path)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn sample() -> Settings {
        Settings {
            control: Control::Off,
            api_url: String::new(),
            brightness: 100.0,
            lights: vec![],
            scene: "streaming".into(),
            default_color: DEFAULT_COLOR,
            ha_url: String::new(),
            ha_token: String::new(),
        }
    }

    #[test]
    fn splits_light_names() {
        assert_eq!(split_names(" Salon, ,Bureau "), ["Salon", "Bureau"]);
    }

    #[test]
    fn patches_only_given_fields() {
        let next = sample()
            .patched(&json!({"brightness": 40, "control": "pause"}))
            .unwrap();
        assert_eq!(next.brightness, 40.0);
        assert_eq!(next.control, Control::Pause);
        assert_eq!(next.scene, "streaming");
    }

    #[test]
    fn rejects_invalid_values() {
        for patch in [
            json!({"brightness": 0}),
            json!({"api_url": "file:///etc/passwd"}),
            json!({"control": "disco"}),
            json!({"default_color": "vert"}),
            json!({"nope": 1}),
            json!([]),
        ] {
            assert!(sample().patched(&patch).is_err(), "{patch}");
        }
    }
}

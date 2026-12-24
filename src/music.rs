//! Lecture de l'API musicale : liens publics Cider (v2) ou MelodyHue.

use crate::color::{self, Rgb};
use serde::Serialize;
use serde_json::Value;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

fn rgb_object(value: &Value) -> Option<Rgb> {
    let channel = |k| value.get(k)?.as_u64().and_then(|n| u8::try_from(n).ok());
    Some(Rgb(channel("r")?, channel("g")?, channel("b")?))
}

#[derive(Clone, Debug, Default, PartialEq, Serialize)]
pub struct NowPlaying {
    pub playing: bool,
    pub title: Option<String>,
    pub artist: Option<String>,
    pub album: Option<String>,
    pub artwork: Option<String>,
    pub link: Option<String>,
    pub position_ms: Option<u64>,
    pub duration_ms: Option<u64>,
    /// Couleur donnée par l'API, utilisée si la pochette est inexploitable.
    pub api_color: Option<Rgb>,
}

pub enum FetchError {
    /// L'API demande de patienter.
    RateLimited(Duration),
    Failed(String),
}

fn text(value: &Value, pointers: &[&str]) -> Option<String> {
    pointers
        .iter()
        .filter_map(|p| value.pointer(p)?.as_str())
        .find(|s| !s.is_empty())
        .map(str::to_owned)
}

fn https(url: Option<String>) -> Option<String> {
    url.filter(|u| u.starts_with("https://"))
}

fn number(value: &Value, pointers: &[&str]) -> Option<u64> {
    pointers
        .iter()
        .find_map(|p| value.pointer(p)?.as_f64())
        .filter(|n| *n >= 0.0)
        .map(|n| n as u64)
}

pub fn parse(data: &Value, now_ms: u64) -> Result<NowPlaying, String> {
    if data.get("playback").is_some() || data.get("version").is_some() {
        Ok(parse_cider(data, now_ms))
    } else if data.get("track").is_some() || data.get("color").is_some() {
        Ok(parse_melodyhue(data))
    } else {
        Err("format de réponse non reconnu (Cider ou MelodyHue attendu)".into())
    }
}

fn parse_cider(data: &Value, now_ms: u64) -> NowPlaying {
    let has_track = data.get("track").is_some_and(Value::is_object);
    let playing = has_track
        && data
            .pointer("/playback/playing")
            .and_then(Value::as_bool)
            .unwrap_or_else(|| data.get("status").and_then(Value::as_str) == Some("playing"));
    let duration_ms = number(data, &["/track/durationMs", "/playback/durationMs"]);
    // La position est datée par `at` : on la ramène à maintenant.
    let position_ms = number(data, &["/playback/positionMs"]).map(|pos| {
        let elapsed = match number(data, &["/playback/at"]) {
            Some(at) if playing => now_ms.saturating_sub(at),
            _ => 0,
        };
        let pos = pos.saturating_add(elapsed);
        duration_ms.map_or(pos, |d| pos.min(d))
    });
    NowPlaying {
        playing,
        title: text(data, &["/track/title"]),
        artist: text(data, &["/track/artist"]),
        album: text(data, &["/track/album/title"]),
        artwork: https(text(data, &["/track/artwork/url"])),
        link: https(text(data, &["/track/urls/appleMusic"])),
        position_ms,
        duration_ms,
        api_color: data
            .pointer("/track/artwork/colors/background")
            .and_then(Value::as_str)
            .and_then(Rgb::from_hex),
    }
}

fn parse_melodyhue(data: &Value) -> NowPlaying {
    let color = data
        .get("color")
        .and_then(rgb_object)
        .or_else(|| data.pointer("/track/color").and_then(rgb_object));
    NowPlaying {
        playing: data
            .pointer("/track/is_playing")
            .and_then(Value::as_bool)
            .unwrap_or(false),
        title: text(data, &["/track/name", "/track/title"]),
        artist: text(data, &["/track/artist", "/track/artists"]),
        album: text(data, &["/track/album"]),
        artwork: https(text(
            data,
            &["/track/album_image_url", "/track/image_url", "/track/image"],
        )),
        link: None,
        position_ms: number(data, &["/track/progress_ms"]),
        duration_ms: number(data, &["/track/duration_ms"]),
        api_color: color,
    }
}

const MAX_ARTWORK_BYTES: usize = 10 * 1024 * 1024;

pub async fn fetch_artwork(http: &reqwest::Client, url: &str) -> Result<Rgb, String> {
    let fail = |e: reqwest::Error| e.without_url().to_string();
    let mut res = http
        .get(url)
        .send()
        .await
        .and_then(|r| r.error_for_status())
        .map_err(fail)?;
    let mut bytes = Vec::new();
    while let Some(chunk) = res.chunk().await.map_err(fail)? {
        if bytes.len() + chunk.len() > MAX_ARTWORK_BYTES {
            return Err("image trop lourde".into());
        }
        bytes.extend_from_slice(&chunk);
    }
    tokio::task::spawn_blocking(move || color::from_artwork(&bytes))
        .await
        .map_err(|e| e.to_string())?
}

pub async fn fetch(http: &reqwest::Client, url: &str) -> Result<NowPlaying, FetchError> {
    // `without_url` : l'adresse contient la clé du lien, on ne la journalise pas.
    let fail = |e: reqwest::Error| FetchError::Failed(e.without_url().to_string());
    let res = http.get(url).send().await.map_err(fail)?;
    if res.status() == reqwest::StatusCode::TOO_MANY_REQUESTS {
        let secs = res
            .headers()
            .get("retry-after")
            .and_then(|v| v.to_str().ok()?.parse().ok())
            .unwrap_or(30u64);
        return Err(FetchError::RateLimited(Duration::from_secs(
            secs.clamp(1, 300),
        )));
    }
    let data: Value = res
        .error_for_status()
        .map_err(fail)?
        .json()
        .await
        .map_err(fail)?;
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default();
    parse(&data, now.as_millis() as u64).map_err(FetchError::Failed)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn cider() -> Value {
        json!({
            "version": 1, "status": "playing",
            "playback": {"playing": true, "positionMs": 1000, "durationMs": 5000, "at": 10_000},
            "track": {
                "title": "Titre", "artist": "Artiste", "album": {"title": "Album"},
                "artwork": {"url": "https://example.test/a.jpg", "colors": {
                    "background": "#5c4e50", "primary": "#f6e9e4", "secondary": "#f6dbc2",
                    "tertiary": "#d7cac7", "quaternary": "#d7beab"}},
                "durationMs": 5000
            },
            "lastPlayed": null
        })
    }

    #[test]
    fn reads_cider() {
        let now = parse(&cider(), 12_000).unwrap();
        assert!(now.playing);
        assert_eq!(now.album.as_deref(), Some("Album"));
        assert_eq!(now.position_ms, Some(3000));
        assert_eq!(now.api_color, Some(Rgb(0x5c, 0x4e, 0x50)));
        assert_eq!(parse(&cider(), 99_000).unwrap().position_ms, Some(5000));
    }

    #[test]
    fn cider_without_track_is_stopped() {
        let data = json!({"version": 1, "status": "playing", "playback": null, "track": null});
        let now = parse(&data, 0).unwrap();
        assert!(!now.playing);
        assert_eq!(now.api_color, None);
    }

    #[test]
    fn reads_melodyhue() {
        let data = json!({"status": "success", "color": {"r": 1, "g": 2, "b": 3},
                          "track": {"id": "x", "is_playing": true, "name": "N"}});
        let now = parse(&data, 0).unwrap();
        assert!(now.playing);
        assert_eq!(now.api_color, Some(Rgb(1, 2, 3)));
    }

    #[test]
    fn unknown_payload_is_an_error() {
        assert!(parse(&json!({"error": "not found"}), 0).is_err());
    }
}

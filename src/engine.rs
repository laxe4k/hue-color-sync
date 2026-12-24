//! Boucle de synchronisation : musique → couleur → lumières.

use crate::{
    color::Rgb,
    config::{Control, HueCredentials, Settings},
    ha,
    hue::Bridge,
    music::{self, FetchError, NowPlaying},
};
use reqwest::Client;
use serde::Serialize;
use std::time::{Duration, Instant};
use tokio::sync::{Mutex, Notify, RwLock};

const TICK: Duration = Duration::from_secs(1);
/// Les liens Cider sont limités à 120 requêtes par minute.
const MUSIC_INTERVAL: Duration = Duration::from_secs(2);
/// Rallume une lampe éteinte entre-temps, même si la couleur n'a pas changé.
const REAPPLY_INTERVAL: Duration = Duration::from_secs(5);
const BRIDGE_RETRY: Duration = Duration::from_secs(15);
const VIEWER_TIMEOUT: Duration = Duration::from_secs(15);
/// Délai avant de considérer la musique en pause, comme overlays-twitch.
const PAUSE_DELAY: Duration = Duration::from_millis(2500);
/// Nombre d'échecs tolérés avant de considérer la musique arrêtée.
const MAX_FAILURES: u32 = 5;

/// Délai entre deux tentatives de création des interrupteurs Home Assistant.
const HA_CREATE_RETRY: Duration = Duration::from_secs(60);

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Mode {
    #[default]
    Off,
    Normal,
    Pause,
}

/// Ce que l'interface affiche ; ne contient aucun secret.
#[derive(Clone, Default, Serialize)]
pub struct Status {
    pub mode: Mode,
    pub now: NowPlaying,
    /// Couleur retenue : celle de la pochette ou, en pause, celle par défaut.
    pub color: Option<Rgb>,
    pub music_error: Option<String>,
    pub ha_error: Option<String>,
    pub bridge_error: Option<String>,
}

pub struct App {
    /// Client standard, certificats vérifiés.
    pub http: Client,
    /// Client du pont Hue, dont le certificat est auto-signé.
    pub hue_http: Client,
    pub settings: RwLock<Settings>,
    pub credentials: RwLock<Option<HueCredentials>>,
    pub bridge: RwLock<Option<Bridge>>,
    pub status: RwLock<Status>,
    pub last_view: Mutex<Option<Instant>>,
    /// Réveille la boucle après un changement de réglage.
    pub wake: Notify,
}

impl App {
    pub fn new(settings: Settings, credentials: Option<HueCredentials>) -> reqwest::Result<Self> {
        let builder = || Client::builder().timeout(Duration::from_secs(5));
        Ok(Self {
            http: builder().build()?,
            hue_http: builder()
                .connect_timeout(Duration::from_secs(3))
                .danger_accept_invalid_certs(true)
                .build()?,
            settings: RwLock::new(settings),
            credentials: RwLock::new(credentials),
            bridge: RwLock::new(None),
            status: RwLock::new(Status::default()),
            last_view: Mutex::new(None),
            wake: Notify::new(),
        })
    }

    async fn is_viewed(&self) -> bool {
        self.last_view
            .lock()
            .await
            .is_some_and(|t| t.elapsed() < VIEWER_TIMEOUT)
    }
}

#[derive(Debug, PartialEq)]
enum Action {
    Nothing,
    Color(Rgb),
    Scene,
}

/// Décide quoi faire des lumières. En pause, le mode Normal active la scène si
/// elle est définie ; `scene_done` évite de la relancer tant que la pause dure.
fn decide(mode: Mode, active: bool, color: Rgb, has_scene: bool, scene_done: bool) -> Action {
    match mode {
        Mode::Off => Action::Nothing,
        Mode::Normal if !active && has_scene && scene_done => Action::Nothing,
        Mode::Normal if !active && has_scene => Action::Scene,
        _ => Action::Color(color),
    }
}

/// Lecture en cours, en ignorant les coupures brèves entre deux morceaux.
#[derive(Default)]
struct Playback {
    active: bool,
    paused_at: Option<Instant>,
}

impl Playback {
    fn update(&mut self, playing: bool, now: Instant) {
        if playing {
            self.active = true;
            self.paused_at = None;
        } else if now - *self.paused_at.get_or_insert(now) >= PAUSE_DELAY {
            self.active = false;
        }
    }
}

/// N'écrit un message que lorsqu'il change.
fn log_change(slot: &mut Option<String>, new: Option<String>, label: &str) {
    if *slot != new {
        match &new {
            Some(e) => eprintln!("⚠️ {label} : {e}"),
            None => println!("✅ {label} : rétabli"),
        }
        *slot = new;
    }
}

#[derive(Default)]
struct Engine {
    now: NowPlaying,
    playback: Playback,
    /// Couleur du morceau.
    color: Option<Rgb>,
    /// Dernière pochette analysée et sa couleur.
    artwork: Option<(String, Rgb)>,
    failures: u32,
    next_fetch: Option<Instant>,
    fetched_url: String,
    next_connect: Option<Instant>,
    next_ha_create: Option<Instant>,
    ha_create_error: Option<String>,
    applied: Option<(Instant, Mode, Rgb, Settings)>,
    scene_done: bool,
    mode: Mode,
    music_error: Option<String>,
    artwork_error: Option<String>,
    ha_error: Option<String>,
    bridge_error: Option<String>,
}

impl Engine {
    /// PAUSE l'emporte sur NORMAL. Un interrupteur absent est créé, sans
    /// empêcher l'autre de fonctionner.
    async fn ha_mode(&mut self, app: &App, s: &Settings) -> (Mode, Option<String>) {
        if s.ha_url.is_empty() || s.ha_token.is_empty() {
            let e = "adresse ou jeton Home Assistant manquant";
            return (Mode::Off, Some(e.into()));
        }
        let read = |switch| ha::read(&app.http, &s.ha_url, &s.ha_token, switch);
        let (pause, normal) = tokio::join!(read(&ha::PAUSE), read(&ha::NORMAL));
        let mode = match (&pause, &normal) {
            (Ok(Some(true)), _) => Mode::Pause,
            (_, Ok(Some(true))) => Mode::Normal,
            _ => Mode::Off,
        };
        let missing = matches!(pause, Ok(None)) || matches!(normal, Ok(None));
        if let Some(e) = pause.err().or(normal.err()) {
            return (mode, Some(e));
        }
        if !missing {
            return (mode, None);
        }
        if self.next_ha_create.is_none_or(|t| Instant::now() >= t) {
            self.next_ha_create = Some(Instant::now() + HA_CREATE_RETRY);
            self.ha_create_error = ha::create_missing(&app.http, &s.ha_url, &s.ha_token)
                .await
                .err();
        }
        (mode, self.ha_create_error.clone())
    }

    async fn refresh_music(&mut self, app: &App, s: &Settings) {
        if s.api_url != self.fetched_url {
            self.fetched_url.clone_from(&s.api_url);
            self.now = NowPlaying::default();
            self.color = None;
            self.next_fetch = None;
            self.failures = 0;
        }
        if s.api_url.is_empty() {
            self.music_error = None;
            return;
        }
        let start = Instant::now();
        if self.next_fetch.is_some_and(|t| start < t) {
            return;
        }
        // Marge : un tick légèrement en avance ne doit pas sauter son tour.
        self.next_fetch = Some(start + MUSIC_INTERVAL - Duration::from_millis(100));
        let error = match music::fetch(&app.http, &s.api_url).await {
            Ok(now) => {
                self.now = now;
                self.failures = 0;
                self.refresh_color(app).await;
                None
            }
            Err(FetchError::RateLimited(wait)) => {
                self.next_fetch = Some(Instant::now() + wait);
                Some(format!(
                    "limite atteinte, reprise dans {} s",
                    wait.as_secs()
                ))
            }
            Err(FetchError::Failed(e)) => {
                self.failures += 1;
                if self.failures >= MAX_FAILURES {
                    self.now.playing = false;
                }
                Some(e)
            }
        };
        log_change(&mut self.music_error, error, "API musicale");
    }

    /// Couleur de la pochette, sinon celle de l'API, sinon la dernière connue.
    async fn refresh_color(&mut self, app: &App) {
        let url = self.now.artwork.clone();
        let known = self.artwork.as_ref().map(|(u, _)| u);
        if let Some(url) = url.as_ref().filter(|u| Some(*u) != known) {
            let error = match music::fetch_artwork(&app.http, url).await {
                Ok(color) => {
                    self.artwork = Some((url.clone(), color));
                    None
                }
                Err(e) => Some(e), // nouvel essai à la prochaine lecture de l'API
            };
            log_change(&mut self.artwork_error, error, "Pochette");
        }
        let sampled = self
            .artwork
            .as_ref()
            .filter(|(u, _)| Some(u) == url.as_ref())
            .map(|(_, color)| *color);
        self.color = sampled.or(self.now.api_color).or(self.color);
    }

    async fn bridge(&mut self, app: &App) -> Option<Bridge> {
        if let Some(bridge) = app.bridge.read().await.clone() {
            return Some(bridge);
        }
        let Some(creds) = app.credentials.read().await.clone() else {
            self.bridge_error = None;
            self.next_connect = None;
            return None;
        };
        if self.next_connect.is_some_and(|t| Instant::now() < t) {
            return None;
        }
        self.next_connect = Some(Instant::now() + BRIDGE_RETRY);
        match Bridge::connect(&app.hue_http, &creds).await {
            Ok(bridge) => {
                println!("✅ Pont Hue connecté (modèle {})", bridge.model);
                self.bridge_error = None;
                *app.bridge.write().await = Some(bridge.clone());
                Some(bridge)
            }
            Err(e) => {
                log_change(&mut self.bridge_error, Some(e), "Pont Hue");
                None
            }
        }
    }

    /// `None` si l'envoi n'est pas encore dû.
    async fn apply_color(
        &mut self,
        bridge: &Bridge,
        s: &Settings,
        mode: Mode,
        rgb: Rgb,
    ) -> Option<Result<(), String>> {
        if self.applied.as_ref().is_some_and(|(at, m, c, old)| {
            at.elapsed() < REAPPLY_INTERVAL && (*m, *c) == (mode, rgb) && old == s
        }) {
            return None;
        }
        let changed = self.applied.as_ref().is_none_or(|a| a.2 != rgb);
        // Mémorisé même en cas d'échec : nouvel essai après REAPPLY_INTERVAL.
        self.applied = Some((Instant::now(), mode, rgb, s.clone()));
        let mut lights = match bridge.lights().await {
            Ok(lights) => lights,
            Err(e) => return Some(Err(e)),
        };
        if mode == Mode::Normal {
            let wanted: Vec<_> = s.lights.iter().map(|n| n.trim().to_lowercase()).collect();
            lights.retain(|l| wanted.contains(&l.name.trim().to_lowercase()));
            if lights.is_empty() {
                return Some(Err("aucune lumière sélectionnée pour le mode Normal".into()));
            }
        }
        if changed {
            println!("🎨 Mode {mode:?} → {rgb:?} sur {} lumière(s)", lights.len());
        }
        let mut result = Ok(());
        for light in &lights {
            if let Err(e) = bridge.set_color(light, rgb, s.brightness).await {
                result = Err(format!("{} : {e}", light.name));
            }
        }
        Some(result)
    }

    async fn tick(&mut self, app: &App) {
        let s = app.settings.read().await.clone();
        let (mode, ha_error) = match s.control {
            Control::HomeAssistant => self.ha_mode(app, &s).await,
            Control::Off => (Mode::Off, None),
            Control::Normal => (Mode::Normal, None),
            Control::Pause => (Mode::Pause, None),
        };
        log_change(&mut self.ha_error, ha_error, "Home Assistant");
        if mode != self.mode {
            println!("▶️ Mode {mode:?}");
            self.mode = mode;
        }

        // Sans mode actif ni page ouverte, inutile de solliciter l'API musicale.
        if mode != Mode::Off || app.is_viewed().await {
            self.refresh_music(app, &s).await;
        }
        self.playback.update(self.now.playing, Instant::now());
        let active = self.playback.active;
        let color = self.color.filter(|_| active).unwrap_or(s.default_color);
        self.publish(app, color).await;

        let bridge = self.bridge(app).await;
        if active || mode == Mode::Pause {
            self.scene_done = false;
        }
        // Avant la première réponse de l'API, on ignore si la musique est en pause.
        let known = !s.api_url.is_empty()
            && (self.music_error.is_none()
                || self.color.is_some()
                || self.failures >= MAX_FAILURES);
        if let Some(bridge) = bridge
            && known
        {
            // `None` : rien n'a été envoyé, l'erreur affichée reste valable.
            let result = match decide(mode, active, color, !s.scene.is_empty(), self.scene_done) {
                Action::Nothing if mode == Mode::Off => {
                    self.applied = None;
                    Some(Ok(()))
                }
                Action::Nothing => None,
                Action::Color(rgb) => self.apply_color(&bridge, &s, mode, rgb).await,
                Action::Scene => {
                    self.applied = None;
                    self.scene_done = true;
                    Some(bridge.activate_scene(&s.scene).await.map(|name| {
                        println!("🌙 Musique en pause, scène « {name} » activée");
                    }))
                }
            };
            if let Some(result) = result {
                log_change(&mut self.bridge_error, result.err(), "Pont Hue");
            }
        }
        self.publish(app, color).await;
    }

    async fn publish(&self, app: &App, color: Rgb) {
        *app.status.write().await = Status {
            mode: self.mode,
            now: self.now.clone(),
            color: Some(color),
            music_error: self.music_error.clone(),
            ha_error: self.ha_error.clone(),
            bridge_error: self.bridge_error.clone(),
        };
    }
}

pub async fn run(app: std::sync::Arc<App>) {
    let mut engine = Engine::default();
    loop {
        engine.tick(&app).await;
        tokio::select! {
            () = tokio::time::sleep(TICK) => {}
            () = app.wake.notified() => {
                engine.next_connect = None;
                engine.next_ha_create = None;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn decides_per_mode() {
        let c = Rgb(1, 2, 3);
        let color = Action::Color(c);
        assert_eq!(decide(Mode::Off, true, c, true, false), Action::Nothing);
        assert_eq!(decide(Mode::Normal, true, c, true, false), color);
        assert_eq!(decide(Mode::Normal, false, c, true, false), Action::Scene);
        assert_eq!(decide(Mode::Normal, false, c, true, true), Action::Nothing);
        assert_eq!(decide(Mode::Normal, false, c, false, true), color);
        assert_eq!(decide(Mode::Pause, false, c, true, true), color);
    }

    #[test]
    fn ignores_short_pauses() {
        let start = Instant::now();
        let at = |ms| start + Duration::from_millis(ms);
        let mut playback = Playback::default();
        playback.update(false, at(0));
        assert!(!playback.active);
        playback.update(true, at(1000));
        playback.update(false, at(2000));
        playback.update(false, at(4000));
        assert!(playback.active);
        playback.update(false, at(4500));
        assert!(!playback.active);
    }
}

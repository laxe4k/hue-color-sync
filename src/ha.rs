//! Home Assistant : lecture des deux interrupteurs qui pilotent le mode, et
//! création automatique de ceux qui manquent.

use futures_util::{SinkExt, StreamExt};
use reqwest::{Client, Url};
use serde_json::{Value, json};
use std::time::Duration;
use tokio_tungstenite::tungstenite::Message;

pub struct Switch {
    /// Home Assistant déduit l'identifiant du nom : les deux doivent s'accorder.
    id: &'static str,
    name: &'static str,
    icon: &'static str,
}

pub const NORMAL: Switch = Switch {
    id: "musique_color_sync",
    name: "Musique Color Sync",
    icon: "mdi:music",
};
pub const PAUSE: Switch = Switch {
    id: "musique_color_sync_pause",
    name: "Musique Color Sync Pause",
    icon: "mdi:music-circle",
};

const CREATE_TIMEOUT: Duration = Duration::from_secs(10);

/// État d'un interrupteur ; `None` s'il n'existe pas.
pub async fn read(
    http: &Client,
    url: &str,
    token: &str,
    switch: &Switch,
) -> Result<Option<bool>, String> {
    let fail = |e: reqwest::Error| e.without_url().to_string();
    let base = url.trim_end_matches('/');
    let res = http
        .get(format!("{base}/api/states/input_boolean.{}", switch.id))
        .bearer_auth(token)
        .send()
        .await
        .map_err(fail)?;
    match res.status().as_u16() {
        200 => {}
        401 | 403 => return Err("jeton Home Assistant refusé".into()),
        404 => return Ok(None),
        code => return Err(format!("Home Assistant a répondu {code}")),
    }
    let body: Value = res.json().await.map_err(fail)?;
    Ok(Some(
        body.get("state").and_then(Value::as_str) == Some("on"),
    ))
}

/// Crée les interrupteurs absents. L'API REST ne le permet pas, seule l'API
/// WebSocket le fait, avec le jeton d'un administrateur.
pub async fn create_missing(http: &Client, url: &str, token: &str) -> Result<(), String> {
    tokio::time::timeout(CREATE_TIMEOUT, create(http, url, token))
        .await
        .unwrap_or_else(|_| Err("Home Assistant ne répond pas".into()))
        .map_err(|e| format!("création des interrupteurs impossible : {e}"))
}

fn websocket_url(url: &str) -> Result<Url, String> {
    let mut url = Url::parse(&format!("{}/api/websocket", url.trim_end_matches('/')))
        .map_err(|e| e.to_string())?;
    let scheme = if url.scheme() == "https" { "wss" } else { "ws" };
    url.set_scheme(scheme)
        .map_err(|()| "adresse invalide".to_owned())?;
    Ok(url)
}

async fn create(http: &Client, url: &str, token: &str) -> Result<(), String> {
    let (socket, _) = tokio_tungstenite::connect_async(websocket_url(url)?.as_str())
        .await
        .map_err(|e| e.to_string())?;
    let mut session = Session { socket, last_id: 0 };
    session.sign_in(token).await?;

    // Échoue tant que Home Assistant n'a pas fini de charger ses interrupteurs :
    // sans cela, un redémarrage pourrait produire des doublons.
    let known = session
        .command(json!({"type": "input_boolean/list"}))
        .await?;
    let known: Vec<&str> = known
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|i| i.get("id")?.as_str())
        .collect();
    for switch in [&NORMAL, &PAUSE] {
        // Déjà créé mais renommé ou désactivé : on respecte ce choix.
        if known.contains(&switch.id) || read(http, url, token, switch).await?.is_some() {
            continue;
        }
        session
            .command(json!({"type": "input_boolean/create",
                            "name": switch.name, "icon": switch.icon}))
            .await?;
        println!(
            "✅ Interrupteur « {} » créé dans Home Assistant",
            switch.name
        );
    }
    session.socket.close(None).await.ok();
    Ok(())
}

struct Session<S> {
    socket: tokio_tungstenite::WebSocketStream<S>,
    last_id: u64,
}

impl<S: tokio::io::AsyncRead + tokio::io::AsyncWrite + Unpin> Session<S> {
    async fn send(&mut self, body: &Value) -> Result<(), String> {
        self.socket
            .send(Message::text(body.to_string()))
            .await
            .map_err(|e| e.to_string())
    }

    async fn receive(&mut self) -> Result<Value, String> {
        while let Some(message) = self.socket.next().await {
            if let Message::Text(text) = message.map_err(|e| e.to_string())? {
                return serde_json::from_str(&text).map_err(|e| e.to_string());
            }
        }
        Err("connexion fermée".into())
    }

    async fn sign_in(&mut self, token: &str) -> Result<(), String> {
        self.receive().await?; // auth_required
        self.send(&json!({"type": "auth", "access_token": token}))
            .await?;
        match self.receive().await?.get("type").and_then(Value::as_str) {
            Some("auth_ok") => Ok(()),
            _ => Err("jeton refusé".into()),
        }
    }

    async fn command(&mut self, mut body: Value) -> Result<Value, String> {
        self.last_id += 1;
        body["id"] = json!(self.last_id);
        self.send(&body).await?;
        loop {
            let reply = self.receive().await?;
            if reply.get("id") != Some(&body["id"]) {
                continue;
            }
            if reply.get("success") == Some(&json!(true)) {
                return Ok(reply.get("result").cloned().unwrap_or_default());
            }
            let code = reply.pointer("/error/code").and_then(Value::as_str);
            return Err(match code {
                Some("unauthorized") => "le jeton doit venir d'un compte administrateur".into(),
                Some("unknown_command") => "Home Assistant est encore en train de démarrer".into(),
                _ => reply
                    .pointer("/error/message")
                    .and_then(Value::as_str)
                    .unwrap_or("réponse inattendue")
                    .into(),
            });
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn builds_websocket_url() {
        for (url, expected) in [
            ("http://ha:8123", "ws://ha:8123/api/websocket"),
            ("https://ha.test/", "wss://ha.test/api/websocket"),
            ("https://ha.test/sub", "wss://ha.test/sub/api/websocket"),
        ] {
            assert_eq!(websocket_url(url).unwrap().as_str(), expected);
        }
    }

    #[test]
    fn names_match_ids() {
        for switch in [NORMAL, PAUSE] {
            assert_eq!(switch.name.to_lowercase().replace(' ', "_"), switch.id);
        }
    }
}

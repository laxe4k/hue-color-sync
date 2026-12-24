//! Connexion à l'interface : sessions en mémoire, portées par un cookie.

use crate::config::Login;
use axum::http::{HeaderMap, header};
use std::{
    collections::HashMap,
    sync::Mutex,
    time::{Duration, Instant},
};
use tokio::sync::Semaphore;

const COOKIE: &str = "hue_session";
const LIFETIME: Duration = Duration::from_secs(30 * 24 * 3600);

pub struct Auth {
    /// Absent = interface libre (accès local).
    login: Option<Login>,
    sessions: Mutex<HashMap<String, Instant>>,
    /// Limite les essais simultanés, chacun étant ralenti en cas d'échec.
    attempts: Semaphore,
}

/// Comparaison dont la durée ne révèle pas où se trouve la différence.
fn same(a: &str, b: &str) -> bool {
    a.len() == b.len() && a.bytes().zip(b.bytes()).fold(0, |d, (a, b)| d | (a ^ b)) == 0
}

fn session_token(headers: &HeaderMap) -> Option<&str> {
    headers
        .get_all(header::COOKIE)
        .iter()
        .filter_map(|v| v.to_str().ok())
        .flat_map(|v| v.split(';'))
        .find_map(|c| c.trim().strip_prefix(COOKIE)?.strip_prefix('='))
}

/// Le cookie n'est limité à HTTPS que si le proxy annonce cette connexion.
fn cookie(headers: &HeaderMap, value: &str, max_age: u64) -> String {
    let https = headers
        .get("x-forwarded-proto")
        .is_some_and(|v| v.as_bytes().starts_with(b"https"));
    let secure = if https { "; Secure" } else { "" };
    format!("{COOKIE}={value}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Lax{secure}")
}

impl Auth {
    pub fn new(login: Option<Login>) -> Self {
        Self {
            login,
            sessions: Mutex::default(),
            attempts: Semaphore::new(4),
        }
    }

    pub fn required(&self) -> bool {
        self.login.is_some()
    }

    pub fn allows(&self, headers: &HeaderMap) -> bool {
        if !self.required() {
            return true;
        }
        let sessions = self.sessions.lock().expect("sessions");
        session_token(headers)
            .and_then(|token| sessions.get(token))
            .is_some_and(|expiry| Instant::now() < *expiry)
    }

    /// Renvoie le cookie de session, ou `None` si les identifiants sont faux.
    pub async fn sign_in(&self, headers: &HeaderMap, user: &str, password: &str) -> Option<String> {
        let _permit = self.attempts.acquire().await.ok()?;
        let expected = self.login.as_ref()?;
        // Majuscules et espaces autour du nom sont ignorés, pas ceux du mot de passe.
        let name = |user: &str| user.trim().to_lowercase();
        let user_ok = same(&name(&expected.user), &name(user));
        let password_ok = same(&expected.password, password);
        if !(user_ok && password_ok) {
            tokio::time::sleep(Duration::from_secs(1)).await;
            return None;
        }
        let mut bytes = [0u8; 32];
        getrandom::fill(&mut bytes).ok()?;
        let token: String = bytes.iter().map(|b| format!("{b:02x}")).collect();
        let now = Instant::now();
        let mut sessions = self.sessions.lock().expect("sessions");
        sessions.retain(|_, expiry| now < *expiry);
        sessions.insert(token.clone(), now + LIFETIME);
        Some(cookie(headers, &token, LIFETIME.as_secs()))
    }

    /// Ferme la session et renvoie le cookie qui efface l'ancien.
    pub fn sign_out(&self, headers: &HeaderMap) -> String {
        if let Some(token) = session_token(headers) {
            self.sessions.lock().expect("sessions").remove(token);
        }
        cookie(headers, "", 0)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn with_cookie(value: &str) -> HeaderMap {
        let mut headers = HeaderMap::new();
        headers.insert(header::COOKIE, value.parse().unwrap());
        headers
    }

    #[tokio::test]
    async fn session_lifecycle() {
        let auth = Auth::new(Some(Login {
            user: "alex".into(),
            password: "secret".into(),
        }));
        let none = HeaderMap::new();
        assert!(!auth.allows(&none));
        for (user, password) in [("alex", "faux"), ("alex", "SECRET"), ("bob", "secret")] {
            assert!(auth.sign_in(&none, user, password).await.is_none());
        }
        assert!(auth.sign_in(&none, " ALEX ", "secret").await.is_some());

        let set = auth.sign_in(&none, "alex", "secret").await.unwrap();
        assert!(set.contains("HttpOnly") && !set.contains("Secure"));
        let session = with_cookie(&format!("a=b; {}", set.split(';').next().unwrap()));
        assert!(auth.allows(&session));
        assert!(!auth.allows(&with_cookie("hue_session=")));

        auth.sign_out(&session);
        assert!(!auth.allows(&session));
    }

    #[test]
    fn open_without_login() {
        assert!(Auth::new(None).allows(&HeaderMap::new()));
    }

    #[test]
    fn secure_cookie_behind_https_proxy() {
        let mut headers = HeaderMap::new();
        headers.insert("x-forwarded-proto", "https".parse().unwrap());
        assert!(cookie(&headers, "x", 1).ends_with("; Secure"));
    }
}

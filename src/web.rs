//! Interface web et API JSON.

use crate::{
    auth::Auth,
    config::{self, Login, Settings},
    engine::App,
    hue::{self, Pairing},
};
use axum::{
    Extension, Json, Router,
    extract::{Request, State},
    http::{HeaderMap, HeaderValue, Method, StatusCode, header},
    middleware::{self, Next},
    response::{IntoResponse, Redirect, Response},
    routing::{get, post},
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{sync::Arc, time::Instant};

type Shared = State<Arc<App>>;

struct ApiError(StatusCode, String);

impl IntoResponse for ApiError {
    fn into_response(self) -> Response {
        (self.0, Json(json!({"error": self.1}))).into_response()
    }
}

fn bad_request(e: impl Into<String>) -> ApiError {
    ApiError(StatusCode::BAD_REQUEST, e.into())
}

fn bad_gateway(e: impl Into<String>) -> ApiError {
    ApiError(StatusCode::BAD_GATEWAY, e.into())
}

pub fn router(app: Arc<App>, login: Option<Login>) -> Router {
    let asset = |mime: &'static str, body: &'static str| {
        get(move || async move { ([(header::CONTENT_TYPE, mime)], body) })
    };
    let auth = Arc::new(Auth::new(login));
    let shared = auth.clone();
    Router::new()
        .route(
            "/",
            asset(
                "text/html; charset=utf-8",
                include_str!("../web/index.html"),
            ),
        )
        .route(
            "/style.css",
            asset("text/css; charset=utf-8", include_str!("../web/style.css")),
        )
        .route(
            "/app.js",
            asset(
                "text/javascript; charset=utf-8",
                include_str!("../web/app.js"),
            ),
        )
        .route(
            "/login",
            asset(
                "text/html; charset=utf-8",
                include_str!("../web/login.html"),
            ),
        )
        .route(
            "/login.js",
            asset(
                "text/javascript; charset=utf-8",
                include_str!("../web/login.js"),
            ),
        )
        .route("/api/login", post(sign_in))
        .route("/api/logout", post(sign_out))
        .route("/api/health", get(|| async { "ok" }))
        .route("/api/color", get(color))
        .route("/api/state", get(state))
        .route("/api/settings", get(get_settings).patch(patch_settings))
        .route("/api/hue", get(hue_resources))
        .route("/api/hue/pair", post(pair))
        .layer(middleware::from_fn(move |req: Request, next: Next| {
            guard(auth.clone(), req, next)
        }))
        .layer(Extension(shared))
        .with_state(app)
}

/// Accessible sans être connecté : la page de connexion et ce dont elle a besoin.
const PUBLIC: [&str; 6] = [
    "/api/health",
    "/login",
    "/login.js",
    "/style.css",
    "/api/login",
    "/api/color",
];

/// Connexion, protection CSRF et en-têtes de sécurité.
async fn guard(auth: Arc<Auth>, req: Request, next: Next) -> Response {
    let path = req.uri().path();
    let allowed = auth.allows(req.headers());
    // Un autre site ne peut pas envoyer ce type sans accord CORS, jamais donné ici.
    let is_json = req
        .headers()
        .get(header::CONTENT_TYPE)
        .is_some_and(|t| t.as_bytes().starts_with(b"application/json"));
    let is_read = matches!(*req.method(), Method::GET | Method::HEAD);

    let mut res = if allowed && path == "/login" {
        Redirect::to("/").into_response()
    } else if !allowed && path == "/" {
        Redirect::to("/login").into_response()
    } else if !allowed && !PUBLIC.contains(&path) {
        ApiError(StatusCode::UNAUTHORIZED, "connexion requise".into()).into_response()
    } else if !is_read && !is_json {
        StatusCode::UNSUPPORTED_MEDIA_TYPE.into_response()
    } else {
        next.run(req).await
    };
    let headers = res.headers_mut();
    for (name, value) in [
        (
            header::CONTENT_SECURITY_POLICY,
            "default-src 'self'; img-src 'self' https: data:; frame-ancestors 'none'; base-uri 'none'",
        ),
        (header::X_CONTENT_TYPE_OPTIONS, "nosniff"),
        (header::REFERRER_POLICY, "no-referrer"),
        (header::CACHE_CONTROL, "no-cache"),
    ] {
        headers.insert(name, HeaderValue::from_static(value));
    }
    res
}

#[derive(Deserialize)]
struct Credentials {
    user: String,
    password: String,
}

async fn sign_in(
    Extension(auth): Extension<Arc<Auth>>,
    headers: HeaderMap,
    Json(given): Json<Credentials>,
) -> Result<Response, ApiError> {
    let cookie = auth
        .sign_in(&headers, &given.user, &given.password)
        .await
        .ok_or_else(|| {
            ApiError(
                StatusCode::UNAUTHORIZED,
                "Utilisateur ou mot de passe incorrect.".into(),
            )
        })?;
    Ok(([(header::SET_COOKIE, cookie)], Json(json!({}))).into_response())
}

async fn sign_out(Extension(auth): Extension<Arc<Auth>>, headers: HeaderMap) -> Response {
    let cookie = auth.sign_out(&headers);
    ([(header::SET_COOKIE, cookie)], Json(json!({}))).into_response()
}

/// Publique, pour la page de connexion : la couleur seule, sans le morceau.
async fn color(State(app): Shared) -> Json<Value> {
    *app.last_view.lock().await = Some(Instant::now());
    Json(json!({"color": app.status.read().await.color}))
}

async fn state(State(app): Shared, Extension(auth): Extension<Arc<Auth>>) -> Json<Value> {
    *app.last_view.lock().await = Some(Instant::now());
    let status = app.status.read().await.clone();
    let paired = app.credentials.read().await.is_some();
    let bridge = app
        .bridge
        .read()
        .await
        .as_ref()
        .map(|b| json!({"ip": b.ip, "model": b.model}));
    let mut body = json!(status);
    body["login_required"] = json!(auth.required());
    body["paired"] = json!(paired);
    body["bridge"] = json!(bridge);
    Json(body)
}

/// Le jeton Home Assistant n'est jamais renvoyé, seulement sa présence.
fn public(settings: &Settings) -> Value {
    let mut body = json!(settings);
    if let Some(fields) = body.as_object_mut() {
        fields.remove("ha_token");
        fields.insert("ha_token_set".into(), json!(!settings.ha_token.is_empty()));
    }
    body
}

async fn get_settings(State(app): Shared) -> Json<Value> {
    Json(public(&*app.settings.read().await))
}

async fn patch_settings(
    State(app): Shared,
    Json(patch): Json<Value>,
) -> Result<Json<Value>, ApiError> {
    let mut current = app.settings.write().await;
    let next = current.patched(&patch).map_err(bad_request)?;
    // Sinon, changer l'adresse suffirait à faire envoyer le jeton ailleurs.
    if next.ha_url != current.ha_url
        && !next.ha_url.is_empty()
        && !next.ha_token.is_empty()
        && patch.get("ha_token").is_none()
    {
        return Err(bad_request(
            "saisissez à nouveau le jeton pour changer l'adresse de Home Assistant",
        ));
    }
    next.save().map_err(|e| {
        ApiError(
            StatusCode::INTERNAL_SERVER_ERROR,
            format!("enregistrement impossible : {e}"),
        )
    })?;
    *current = next;
    let body = public(&current);
    drop(current);
    app.wake.notify_one();
    Ok(Json(body))
}

async fn hue_resources(State(app): Shared) -> Result<Json<Value>, ApiError> {
    let bridge = app
        .bridge
        .read()
        .await
        .clone()
        .ok_or_else(|| bad_gateway("pont Hue non connecté"))?;
    let (lights, scenes) =
        tokio::try_join!(bridge.lights(), bridge.scenes()).map_err(bad_gateway)?;
    Ok(Json(json!({"lights": lights, "scenes": scenes})))
}

#[derive(Deserialize)]
struct PairRequest {
    ip: Option<String>,
}

async fn pair(State(app): Shared, Json(req): Json<PairRequest>) -> Result<Json<Value>, ApiError> {
    let given = req
        .ip
        .map(|ip| ip.trim().to_owned())
        .filter(|ip| !ip.is_empty())
        .or_else(config::bridge_ip_hint);
    let ip = match given {
        Some(ip) => ip,
        None => hue::discover(&app.http)
            .await
            .map_err(|e| bad_gateway(format!("recherche du pont impossible : {e}")))?
            .ok_or_else(|| bad_gateway("aucun pont trouvé, saisissez son adresse IP"))?,
    };
    if !hue::valid_host(&ip) {
        return Err(bad_request("adresse du pont invalide"));
    }
    match hue::pair(&app.hue_http, &ip).await.map_err(bad_gateway)? {
        Pairing::Waiting => Ok(Json(json!({"status": "waiting", "ip": ip}))),
        Pairing::Done(creds) => {
            let saved = creds.save();
            *app.credentials.write().await = Some(creds);
            *app.bridge.write().await = None;
            app.wake.notify_one();
            saved.map_err(|e| {
                ApiError(
                    StatusCode::INTERNAL_SERVER_ERROR,
                    format!("pont appairé, mais enregistrement impossible : {e}"),
                )
            })?;
            println!("✅ Pont Hue appairé");
            Ok(Json(json!({"status": "paired", "ip": ip})))
        }
    }
}

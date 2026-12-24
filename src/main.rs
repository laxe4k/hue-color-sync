mod auth;
mod color;
mod config;
mod engine;
mod ha;
mod hue;
mod music;
mod web;

use std::{error::Error, sync::Arc};

#[tokio::main]
async fn main() -> Result<(), Box<dyn Error>> {
    dotenvy::dotenv().ok();
    if std::env::args().nth(1).as_deref() == Some("healthcheck") {
        return healthcheck().await;
    }

    let settings = config::Settings::load()?;
    let credentials = config::HueCredentials::load();
    if credentials.is_none() {
        println!("🔗 Aucun pont Hue configuré : ouvrez l'interface pour l'appairer");
    }
    let app = Arc::new(engine::App::new(settings, credentials)?);

    let address = config::bind_address();
    let listener = match tokio::net::TcpListener::bind(&address).await {
        Ok(listener) => listener,
        Err(e) => {
            eprintln!("❌ Impossible d'écouter sur {address} : {e}");
            eprintln!("   Choisissez un autre port avec BIND_ADDR, par exemple 127.0.0.1:8788");
            std::process::exit(1);
        }
    };
    let login = config::ui_login();
    let local = listener.local_addr()?;
    if login.is_none() && !local.ip().is_loopback() {
        eprintln!("❌ L'interface serait ouverte à tout le réseau sans mot de passe.");
        eprintln!("   Définissez UI_PASSWORD (et UI_USER, « admin » par défaut).");
        std::process::exit(1);
    }
    println!("🎵 Hue Color Sync : http://{local}");

    let engine = tokio::spawn(engine::run(app.clone()));
    let server = axum::serve(listener, web::router(app, login)).with_graceful_shutdown(shutdown());
    tokio::select! {
        result = server => Ok(result?),
        // La boucle ne se termine jamais d'elle-même : mieux vaut redémarrer
        // que d'afficher une interface qui ne pilote plus rien.
        _ = engine => Err("la synchronisation s'est arrêtée".into()),
    }
}

/// `hue-color-sync healthcheck` : interroge l'instance locale. Évite d'ajouter
/// curl à l'image Docker.
async fn healthcheck() -> Result<(), Box<dyn Error>> {
    let address = config::bind_address();
    let port = address.rsplit(':').next().unwrap_or_default();
    reqwest::Client::builder()
        .timeout(std::time::Duration::from_secs(3))
        .no_proxy()
        .build()?
        .get(format!("http://127.0.0.1:{port}/api/health"))
        .send()
        .await?
        .error_for_status()?;
    Ok(())
}

async fn shutdown() {
    #[cfg(unix)]
    {
        use tokio::signal::unix::{SignalKind, signal};
        let mut term = signal(SignalKind::terminate()).expect("signal SIGTERM");
        tokio::select! {
            _ = tokio::signal::ctrl_c() => {}
            _ = term.recv() => {}
        }
    }
    #[cfg(not(unix))]
    tokio::signal::ctrl_c().await.ok();
}

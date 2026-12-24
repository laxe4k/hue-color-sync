mod auth;
mod color;
mod config;
mod engine;
mod hue;
mod music;
mod web;

use std::{error::Error, sync::Arc};

#[tokio::main]
async fn main() -> Result<(), Box<dyn Error>> {
    dotenvy::dotenv().ok();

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

    tokio::spawn(engine::run(app.clone()));
    axum::serve(listener, web::router(app, login))
        .with_graceful_shutdown(shutdown())
        .await?;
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

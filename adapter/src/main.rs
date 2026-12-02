mod config;
mod contract;
mod inbound;
mod jsonpath;
mod mapper;
mod outbound;
mod profile;
mod secrets;
mod state;
mod streams;

use std::sync::Arc;

use axum::routing::get;
use axum::Router;
use tracing::info;

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    dotenvy::dotenv().ok();
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| tracing_subscriber::EnvFilter::new("info")),
        )
        .init();

    let config = config::Config::from_env()?;
    let bind = config.bind.clone();

    let profiles = profile::ProfileStore::load_dir(&config.profiles_dir)?;
    info!("loaded channel profiles: {:?}", profiles.ids());

    let secrets = secrets::SecretStore::from_env();
    let client = redis::Client::open(config.redis_url.clone())?;
    let connection = client.get_multiplexed_async_connection().await?;

    let state = state::AppState {
        config: Arc::new(config),
        profiles: Arc::new(profiles),
        secrets: Arc::new(secrets),
        redis: connection,
        http: reqwest::Client::new(),
    };

    let worker_state = state.clone();
    tokio::spawn(async move {
        if let Err(error) = outbound::run(worker_state).await {
            tracing::error!("outbound worker stopped: {error:#}");
        }
    });

    let app = Router::new()
        .route("/health", get(health))
        .route(
            "/webhook/:channel",
            get(inbound::handshake).post(inbound::receive),
        )
        .with_state(state);

    let listener = tokio::net::TcpListener::bind(&bind).await?;
    info!("universal social adapter listening on {bind}");
    axum::serve(listener, app).await?;

    Ok(())
}

async fn health() -> &'static str {
    "ok"
}

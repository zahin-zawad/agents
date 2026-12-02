use std::sync::Arc;

use crate::config::Config;
use crate::profile::ProfileStore;
use crate::secrets::SecretStore;

#[derive(Clone)]
pub struct AppState {
    pub config: Arc<Config>,
    pub profiles: Arc<ProfileStore>,
    pub secrets: Arc<SecretStore>,
    pub redis: redis::aio::MultiplexedConnection,
    pub http: reqwest::Client,
}

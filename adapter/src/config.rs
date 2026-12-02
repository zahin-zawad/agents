use std::env;

use anyhow::{Context, Result};

#[derive(Clone, Debug)]
pub struct Config {
    pub bind: String,
    pub graph_base: String,
    pub graph_version: String,
    pub page_id: String,
    pub default_shop_id: String,
    pub inbox_stream: String,
    pub outbox_stream: String,
    pub stream_group: String,
    pub redis_url: String,
    pub profiles_dir: String,
    pub webhook_verify_token: Option<String>,
    pub shop_accounts: Vec<(String, String)>,
}

impl Config {
    pub fn from_env() -> Result<Self> {
        let shop_accounts = env::var("SHOP_ACCOUNTS")
            .ok()
            .and_then(|raw| serde_json::from_str::<serde_json::Map<String, serde_json::Value>>(&raw).ok())
            .map(|m| {
                m.into_iter()
                    .filter_map(|(k, v)| v.as_str().map(|s| (k, s.to_string())))
                    .collect()
            })
            .unwrap_or_default();

        Ok(Self {
            bind: env::var("ADAPTER_BIND").unwrap_or_else(|_| "0.0.0.0:8080".to_string()),
            graph_base: env::var("META_GRAPH_BASE")
                .unwrap_or_else(|_| "https://graph.facebook.com".to_string()),
            graph_version: env::var("META_GRAPH_VERSION").unwrap_or_else(|_| "v23.0".to_string()),
            page_id: env::var("META_PAGE_ID").context("META_PAGE_ID is required")?,
            default_shop_id: env::var("DEFAULT_SHOP_ID").unwrap_or_else(|_| "shop_01".to_string()),
            inbox_stream: env::var("INBOX_STREAM").unwrap_or_else(|_| "inbox_stream".to_string()),
            outbox_stream: env::var("OUTBOX_STREAM").unwrap_or_else(|_| "outbox_stream".to_string()),
            stream_group: env::var("STREAM_GROUP").unwrap_or_else(|_| "core".to_string()),
            redis_url: env::var("REDIS_URL").unwrap_or_else(|_| "redis://127.0.0.1:6379/0".to_string()),
            profiles_dir: env::var("PROFILES_DIR").unwrap_or_else(|_| "profiles".to_string()),
            webhook_verify_token: env::var("WEBHOOK_VERIFY_TOKEN").ok(),
            shop_accounts,
        })
    }

    /// Map a platform account id (e.g. a Page id) to an internal shop id.
    pub fn shop_for_account(&self, account_id: Option<&str>) -> String {
        if let Some(acc) = account_id {
            for (platform_id, shop_id) in &self.shop_accounts {
                if platform_id == acc {
                    return shop_id.clone();
                }
            }
        }
        self.default_shop_id.clone()
    }
}

pub mod dedupe;
pub mod ratelimit;
pub mod signature;

use axum::body::Bytes;
use axum::extract::{Path, Query, State};
use axum::http::{HeaderMap, StatusCode};
use axum::response::{IntoResponse, Response};
use serde_json::Value;
use std::collections::HashMap;
use tracing::{error, info, warn};

use crate::mapper;
use crate::profile::Profile;
use crate::secrets::SecretStore;
use crate::state::AppState;
use crate::streams;

/// One-time webhook handshake (e.g. Meta's `hub.challenge` echo).
pub async fn handshake(
    State(state): State<AppState>,
    Path(channel): Path<String>,
    Query(params): Query<HashMap<String, String>>,
) -> Response {
    let Some(profile) = state.profiles.get(&channel) else {
        return (StatusCode::NOT_FOUND, "unknown channel").into_response();
    };

    if profile.inbound.handshake.as_deref() == Some("challenge_echo") {
        if let Some(expected) = &state.config.webhook_verify_token {
            if params.get("hub.verify_token") != Some(expected) {
                return (StatusCode::FORBIDDEN, "bad verify token").into_response();
            }
        }
        if let Some(challenge) = params.get("hub.challenge") {
            return (StatusCode::OK, challenge.clone()).into_response();
        }
    }

    (StatusCode::OK, "ok").into_response()
}

/// Receive, verify, deduplicate, rate limit, map and enqueue. Returns 200 fast.
pub async fn receive(
    State(state): State<AppState>,
    Path(channel): Path<String>,
    headers: HeaderMap,
    body: Bytes,
) -> Response {
    let Some(profile) = state.profiles.get(&channel) else {
        return (StatusCode::NOT_FOUND, "unknown channel").into_response();
    };

    if !verify_request(profile, &state.secrets, &headers, &body) {
        warn!(channel = %channel, "webhook signature rejected");
        return (StatusCode::UNAUTHORIZED, "invalid signature").into_response();
    }

    let payload: Value = match serde_json::from_slice(&body) {
        Ok(value) => value,
        Err(error) => {
            warn!(channel = %channel, "invalid webhook json: {error}");
            return (StatusCode::BAD_REQUEST, "invalid json").into_response();
        }
    };

    let messages = mapper::map_webhook(profile, &state.config, &payload);
    let limit = profile
        .limits
        .messages_per_minute_per_customer
        .unwrap_or(20);

    let mut conn = state.redis.clone();

    for message in messages {
        let mut dedupe_key: Option<String> = None;
        if let Some(message_id) = &message.message_id {
            let key = format!("dedupe:{channel}:{message_id}");
            match dedupe::is_new(&mut conn, &key).await {
                Ok(true) => dedupe_key = Some(key),
                Ok(false) => {
                    info!(channel = %channel, message_id = %message_id, "duplicate dropped");
                    continue;
                }
                Err(error) => {
                    error!("dedupe failed: {error:#}");
                    return (StatusCode::SERVICE_UNAVAILABLE, "queue unavailable").into_response();
                }
            }
        }

        let rate_key = format!("rate:{channel}:{}", message.customer_channel_id);
        match ratelimit::allow(&mut conn, &rate_key, limit).await {
            Ok(true) => {}
            Ok(false) => {
                warn!(channel = %channel, customer = %message.customer_channel_id, "rate limited");
                continue;
            }
            Err(error) => {
                error!("rate limit check failed: {error:#}");
                return (StatusCode::SERVICE_UNAVAILABLE, "queue unavailable").into_response();
            }
        }

        if let Err(error) =
            streams::xadd_json(&mut conn, &state.config.inbox_stream, "payload", &message).await
        {
            error!("enqueue failed: {error:#}");
            // Release the dedupe claim so the platform's retry is not dropped.
            if let Some(key) = dedupe_key {
                let _: redis::RedisResult<i64> = redis::cmd("DEL")
                    .arg(key)
                    .query_async(&mut conn)
                    .await;
            }
            return (StatusCode::SERVICE_UNAVAILABLE, "queue unavailable").into_response();
        }
    }

    (StatusCode::OK, "EVENT_RECEIVED").into_response()
}

fn verify_request(
    profile: &Profile,
    secrets: &SecretStore,
    headers: &HeaderMap,
    body: &[u8],
) -> bool {
    let verify = &profile.inbound.verify;

    match verify.method.as_str() {
        "hmac_sha256" => {
            let (Some(header_name), Some(secret_ref)) = (&verify.header, &verify.secret_ref) else {
                return false;
            };
            let Some(secret) = secrets.resolve(secret_ref) else {
                error!("missing secret {secret_ref}");
                return false;
            };
            let Some(header_value) = headers.get(header_name).and_then(|h| h.to_str().ok()) else {
                return false;
            };
            signature::verify_hmac_sha256(&secret, header_value, body)
        }
        "shared_secret" => {
            let (Some(header_name), Some(secret_ref)) = (&verify.header, &verify.secret_ref) else {
                return false;
            };
            let Some(secret) = secrets.resolve(secret_ref) else {
                return false;
            };
            headers.get(header_name).and_then(|h| h.to_str().ok()) == Some(secret.as_str())
        }
        "none" => true,
        other => {
            error!("unsupported verification method {other}");
            false
        }
    }
}

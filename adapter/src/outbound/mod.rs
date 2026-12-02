pub mod errors;
pub mod render;
pub mod send;

use std::time::Duration;

use anyhow::Result;
use redis::aio::MultiplexedConnection;
use redis::streams::{StreamReadOptions, StreamReadReply};
use redis::AsyncCommands;
use tracing::{error, info, warn};

use crate::contract::OutboundMessage;
use crate::state::AppState;
use crate::streams;

pub async fn run(state: AppState) -> Result<()> {
    // A blocking XREADGROUP must not share a connection with normal commands,
    // or every webhook would wait behind the 5 second read.
    let client = redis::Client::open(state.config.redis_url.clone())?;
    let mut reader = client.get_multiplexed_async_connection().await?;
    let mut commands = state.redis.clone();

    streams::ensure_group(
        &mut commands,
        &state.config.outbox_stream,
        &state.config.stream_group,
    )
    .await?;

    let options = StreamReadOptions::default()
        .group(&state.config.stream_group, "adapter-1")
        .count(10)
        .block(5_000);

    loop {
        let reply: StreamReadReply = match reader
            .xread_options(
                &[state.config.outbox_stream.as_str()],
                &[">"],
                &options,
            )
            .await
        {
            Ok(reply) => reply,
            Err(error) => {
                error!("outbox xreadgroup failed: {error}");
                tokio::time::sleep(Duration::from_secs(1)).await;
                continue;
            }
        };

        for key in reply.keys {
            for entry in key.ids {
                let Some(raw) = entry.map.get("payload") else {
                    continue;
                };
                let payload: String = match redis::from_redis_value(raw) {
                    Ok(value) => value,
                    Err(error) => {
                        error!("bad outbound field: {error}");
                        ack(&mut commands, &state.config.outbox_stream, &state.config.stream_group, &entry.id).await;
                        continue;
                    }
                };
                let message: OutboundMessage = match serde_json::from_str(&payload) {
                    Ok(message) => message,
                    Err(error) => {
                        error!("bad outbound payload: {error}");
                        ack(&mut commands, &state.config.outbox_stream, &state.config.stream_group, &entry.id).await;
                        continue;
                    }
                };

                process(&state, &message).await;
                ack(&mut commands, &state.config.outbox_stream, &state.config.stream_group, &entry.id).await;
            }
        }
    }
}

async fn process(state: &AppState, message: &OutboundMessage) {
    let Some(profile) = state.profiles.get(&message.channel) else {
        warn!(channel = %message.channel, "no profile for channel");
        return;
    };

    let token = profile
        .login
        .token_ref
        .as_ref()
        .and_then(|reference| state.secrets.resolve(reference))
        .unwrap_or_default();

    let action_name = render::choose_action(profile, message);
    let Some(request) = render::render(
        profile,
        message,
        &action_name,
        &token,
        &state.config.page_id,
        &state.config.graph_base,
        &state.config.graph_version,
    ) else {
        warn!(channel = %message.channel, action = %action_name, "no outbound action in profile");
        return;
    };

    let mut conn = state.redis.clone();
    let idempotency_key = format!("out:{}", message.idempotency_key);
    let already_sent: i64 = redis::cmd("EXISTS")
        .arg(&idempotency_key)
        .query_async(&mut conn)
        .await
        .unwrap_or(0);
    if already_sent > 0 {
        info!(key = %message.idempotency_key, "outbound already sent, skipping");
        return;
    }

    for attempt in 1..=3u32 {
        match send::send(&state.http, &request).await {
            Ok(outcome) if outcome.status < 300 => {
                let platform_id =
                    send::extract_response_id(&outcome.body, request.response_id.as_deref());
                match platform_id {
                    Some(id) => info!(
                        channel = %message.channel,
                        action = %action_name,
                        platform_message_id = %id,
                        "outbound sent"
                    ),
                    None => info!(
                        channel = %message.channel,
                        action = %action_name,
                        "outbound sent"
                    ),
                }
                let _: redis::RedisResult<String> = redis::cmd("SET")
                    .arg(&idempotency_key)
                    .arg("1")
                    .arg("EX")
                    .arg(86_400)
                    .query_async(&mut conn)
                    .await;
                return;
            }
            Ok(outcome) => {
                let code = errors::standard_error(profile, outcome.status, &outcome.body);
                let preview: String = outcome.raw.chars().take(500).collect();
                warn!(
                    channel = %message.channel,
                    status = outcome.status,
                    code = %code,
                    body = %preview,
                    "outbound rejected"
                );
                if matches!(
                    code.as_str(),
                    "auth_expired" | "content_rejected" | "invalid_recipient" | "window_closed"
                ) {
                    return;
                }
            }
            Err(error) => {
                warn!(channel = %message.channel, attempt, "outbound network error: {error:#}");
            }
        }
        tokio::time::sleep(Duration::from_millis(300 * u64::from(attempt))).await;
    }

    error!(
        channel = %message.channel,
        key = %message.idempotency_key,
        "giving up on outbound after retries"
    );
}

async fn ack(
    conn: &mut MultiplexedConnection,
    stream: &str,
    group: &str,
    id: &str,
) {
    let _: redis::RedisResult<i64> = redis::cmd("XACK")
        .arg(stream)
        .arg(group)
        .arg(id)
        .query_async(conn)
        .await;
}

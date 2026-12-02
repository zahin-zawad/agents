//! Turns a platform webhook body into the common message format using the
//! `inbound.events` rules from the channel profile (doc 11 section 11.3).

use std::collections::{HashMap, HashSet};

use chrono::{TimeZone, Utc};
use serde_json::{Map, Value};

use crate::config::Config;
use crate::contract::CommonMessage;
use crate::jsonpath::{resolve_list, resolve_one, resolve_spec, scalar_string};
use crate::profile::{EventRule, Profile};

pub fn map_webhook(profile: &Profile, config: &Config, body: &Value) -> Vec<CommonMessage> {
    let mut messages = Vec::new();
    let mut claimed: HashSet<String> = HashSet::new();

    for rule in &profile.inbound.events {
        for item in resolve_list(body, &rule.match_path) {
            // The same platform event can match several rules (e.g. a quick
            // reply is also a message). First rule in the profile wins.
            let identity = serde_json::to_string(&item).unwrap_or_default();
            if claimed.contains(&identity) {
                continue;
            }
            if !when_matches(&item, &rule.when) {
                continue;
            }
            claimed.insert(identity);

            if let Some(message) = build_message(profile, config, rule, &item) {
                messages.push(message);
            }
        }
    }

    messages
}

fn build_message(
    profile: &Profile,
    config: &Config,
    rule: &EventRule,
    item: &Value,
) -> Option<CommonMessage> {
    let mut content = Map::new();
    let mut customer_channel_id = None;
    let mut message_id = None;
    let mut received_at = None;
    let mut explicit_type = None;
    let mut account_id = None;
    let mut conversation_key = None;

    for (field, spec) in &rule.map {
        let value = resolve_spec(item, spec);
        match field.as_str() {
            "customer_channel_id" => customer_channel_id = value.as_ref().and_then(scalar_string),
            "message_id" => message_id = value.as_ref().and_then(scalar_string),
            "received_at" => received_at = value.as_ref().and_then(normalize_time),
            "message_type" => explicit_type = value.as_ref().and_then(scalar_string),
            "shop_id_from" => account_id = value.as_ref().and_then(scalar_string),
            "conversation_key" => conversation_key = value.as_ref().and_then(scalar_string),
            _ => {
                if let Some(value) = value {
                    content.insert(field.clone(), value);
                }
            }
        }
    }

    let customer_channel_id = customer_channel_id?;
    // Delivery/read receipts and other non-message events map to an empty
    // content object. They are not customer messages, so never enqueue them.
    if content.is_empty() {
        return None;
    }
    let shop_id = config.shop_for_account(account_id.as_deref());
    let channel = profile.id.clone();
    let conversation_id = conversation_key
        .unwrap_or_else(|| format!("{shop_id}:{channel}:{customer_channel_id}"));

    let message_type = match explicit_type.as_deref() {
        Some("auto") | None => infer_type(&content),
        Some(other) => other.to_string(),
    };

    let reply_context = rule.reply_context.as_ref().map(|mapping| {
        let mut object = Map::new();
        for (key, spec) in mapping {
            if let Some(value) = resolve_spec(item, spec) {
                object.insert(key.clone(), value);
            }
        }
        Value::Object(object)
    });

    Some(CommonMessage {
        shop_id,
        channel,
        conversation_id,
        customer_channel_id,
        message_id,
        message_type,
        content: Value::Object(content),
        reply_context,
        received_at: received_at.unwrap_or_else(now_iso),
    })
}

fn when_matches(item: &Value, conditions: &HashMap<String, Value>) -> bool {
    for (path, expected) in conditions {
        let actual = resolve_one(item, path);
        let present = actual.as_ref().map(|v| !is_empty(v)).unwrap_or(false);

        match expected {
            Value::String(s) if s == "*" => {
                if !present {
                    return false;
                }
            }
            Value::Null => {
                if present {
                    return false;
                }
            }
            Value::String(s) => {
                let got = actual.as_ref().and_then(scalar_string);
                if got.as_deref() != Some(s.as_str()) {
                    return false;
                }
            }
            other => {
                if actual.as_ref() != Some(other) {
                    return false;
                }
            }
        }
    }
    true
}

fn is_empty(value: &Value) -> bool {
    match value {
        Value::Null => true,
        Value::String(s) => s.is_empty(),
        Value::Array(a) => a.is_empty(),
        Value::Object(o) => o.is_empty(),
        _ => false,
    }
}

fn infer_type(content: &Map<String, Value>) -> String {
    let text = content.get("text").and_then(|v| v.as_str()).unwrap_or("");
    if !text.is_empty() {
        return "text".to_string();
    }
    match content.get("media_type").and_then(|v| v.as_str()) {
        Some("audio") | Some("voice") => "voice".to_string(),
        Some("image") => "image".to_string(),
        Some("file") => "document".to_string(),
        _ => "text".to_string(),
    }
}

fn normalize_time(value: &Value) -> Option<String> {
    match value {
        Value::String(text) => {
            if text.parse::<i64>().is_ok() {
                return normalize_time(&Value::Number(text.parse().ok()?));
            }
            Some(text.clone())
        }
        Value::Number(number) => {
            let raw = number.as_i64()?;
            let millis = if raw > 10_000_000_000 { raw } else { raw * 1000 };
            Utc.timestamp_millis_opt(millis)
                .single()
                .map(|dt| dt.to_rfc3339())
        }
        _ => None,
    }
}

fn now_iso() -> String {
    Utc::now().to_rfc3339()
}

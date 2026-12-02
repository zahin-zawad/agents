use std::collections::HashMap;

use serde_json::{Map, Value};

use crate::contract::{Choice, OutboundMessage};
use crate::profile::{Action, Profile};

pub struct RenderedRequest {
    pub method: String,
    pub url: String,
    pub headers: Vec<(String, String)>,
    pub body: Value,
    pub response_id: Option<String>,
}

pub fn choose_action(profile: &Profile, message: &OutboundMessage) -> String {
    if let Some(context) = &message.reply_context {
        match context.get("mode").and_then(|value| value.as_str()) {
            Some("public") => return "public_reply".to_string(),
            Some("private") => return "private_reply".to_string(),
            _ => {}
        }
    }

    let has_attachments = message
        .payload
        .attachments
        .as_ref()
        .map(|items| !items.is_empty())
        .unwrap_or(false);
    if has_attachments {
        return "send_image".to_string();
    }

    let has_choices = message
        .payload
        .choices
        .as_ref()
        .map(|items| !items.is_empty())
        .unwrap_or(false);
    if profile.capabilities.buttons && has_choices {
        return "send_buttons".to_string();
    }

    "send_text".to_string()
}

pub fn render(
    profile: &Profile,
    message: &OutboundMessage,
    action_name: &str,
    token: &str,
    page_id: &str,
    base: &str,
    version: &str,
) -> Option<RenderedRequest> {
    let action = profile
        .outbound
        .get(action_name)
        .or_else(|| profile.outbound.get("send_text"))?;

    let mut context: HashMap<String, Value> = HashMap::new();
    context.insert("token".to_string(), Value::String(token.to_string()));
    context.insert("page_id".to_string(), Value::String(page_id.to_string()));
    context.insert("base".to_string(), Value::String(base.to_string()));
    context.insert("version".to_string(), Value::String(version.to_string()));
    context.insert(
        "customer_channel_id".to_string(),
        Value::String(message.customer_channel_id.clone()),
    );
    context.insert(
        "text".to_string(),
        Value::String(message.payload.text.clone()),
    );

    if let Some(choices) = &message.payload.choices {
        context.insert(
            "choices".to_string(),
            build_choices(action, choices).unwrap_or(Value::Array(Vec::new())),
        );
    }

    if let Some(context_value) = &message.reply_context {
        if let Some(comment_id) = context_value.get("comment_id") {
            context.insert("comment_id".to_string(), comment_id.clone());
        }
    }

    if let Some(attachment) = message
        .payload
        .attachments
        .as_ref()
        .and_then(|items| items.first())
    {
        context.insert(
            "attachment_ref".to_string(),
            Value::String(attachment.reference.clone()),
        );
        context.insert(
            "attachment_kind".to_string(),
            Value::String(attachment.kind.clone()),
        );
    }

    let url = substitute_string(&action.url, &context);
    let headers = action
        .headers
        .iter()
        .map(|(name, value)| (name.clone(), substitute_string(value, &context)))
        .collect();
    let body = substitute(&action.body, &context);

    Some(RenderedRequest {
        method: action.method.clone(),
        url,
        headers,
        body,
        response_id: action.response_id.clone(),
    })
}

fn build_choices(action: &Action, choices: &[Choice]) -> Option<Value> {
    let template = action.choice_template.as_ref()?;
    let items = choices
        .iter()
        .map(|choice| {
            let mut context: HashMap<String, Value> = HashMap::new();
            context.insert("id".to_string(), Value::String(choice.id.clone()));
            context.insert("label".to_string(), Value::String(choice.label.clone()));
            substitute(template, &context)
        })
        .collect();
    Some(Value::Array(items))
}

fn substitute(value: &Value, context: &HashMap<String, Value>) -> Value {
    match value {
        Value::String(text) => {
            if let Some(key) = exact_key(text) {
                if let Some(replacement) = context.get(key) {
                    return replacement.clone();
                }
            }
            Value::String(substitute_string(text, context))
        }
        Value::Array(items) => {
            Value::Array(items.iter().map(|item| substitute(item, context)).collect())
        }
        Value::Object(object) => {
            let mut mapped = Map::new();
            for (key, item) in object {
                mapped.insert(key.clone(), substitute(item, context));
            }
            Value::Object(mapped)
        }
        other => other.clone(),
    }
}

fn exact_key(text: &str) -> Option<&str> {
    if text.starts_with('{') && text.ends_with('}') && text.len() > 2 {
        Some(&text[1..text.len() - 1])
    } else {
        None
    }
}

fn substitute_string(template: &str, context: &HashMap<String, Value>) -> String {
    let mut result = template.to_string();
    for (key, value) in context {
        let rendered = match value {
            Value::String(text) => text.clone(),
            Value::Number(number) => number.to_string(),
            Value::Bool(flag) => flag.to_string(),
            _ => serde_json::to_string(value).unwrap_or_default(),
        };
        result = result.replace(&format!("{{{key}}}"), &rendered);
    }
    result
}

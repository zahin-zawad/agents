use serde_json::Value;

use crate::profile::Profile;

/// Map a platform error to one of the standard codes (doc 11 section 11.6).
pub fn standard_error(profile: &Profile, status: u16, body: &Value) -> String {
    let platform_code = body
        .get("error")
        .and_then(|error| error.get("code"))
        .or_else(|| body.get("error").and_then(|error| error.get("error_code")))
        .or_else(|| body.get("code"));

    if let Some(code) = platform_code {
        let code = code.to_string();
        let mut fallback = None;
        for (standard, platform) in &profile.errors {
            match platform {
                Value::String(value) if value == "*" => fallback = Some(standard.clone()),
                Value::String(value) if value == &code => return standard.clone(),
                Value::Number(value) if value.to_string() == code => return standard.clone(),
                _ => {}
            }
        }
        if let Some(fallback) = fallback {
            return fallback;
        }
    }

    if status == 429 {
        return "rate_limited".to_string();
    }
    if status == 401 || status == 403 {
        return "auth_expired".to_string();
    }
    if status >= 500 {
        return "platform_down".to_string();
    }
    "unknown".to_string()
}

use anyhow::{anyhow, Result};
use reqwest::Method;
use serde_json::Value;

use super::render::RenderedRequest;

pub struct SendOutcome {
    pub status: u16,
    pub body: Value,
    pub raw: String,
}

pub async fn send(http: &reqwest::Client, request: &RenderedRequest) -> Result<SendOutcome> {
    let method = Method::from_bytes(request.method.as_bytes())
        .map_err(|error| anyhow!("invalid HTTP method: {error}"))?;

    let mut builder = http.request(method, &request.url);
    for (name, value) in &request.headers {
        builder = builder.header(name, value);
    }

    let response = builder.json(&request.body).send().await?;
    let status = response.status().as_u16();
    let raw = response.text().await.unwrap_or_default();
    let body = serde_json::from_str(&raw).unwrap_or(Value::Null);

    Ok(SendOutcome { status, body, raw })
}

pub fn extract_response_id(body: &Value, path: Option<&str>) -> Option<String> {
    let path = path?;
    let mut current = body;

    for segment in path.split('.') {
        if let Some(open) = segment.find('[') {
            let name = &segment[..open];
            if !name.is_empty() {
                current = current.get(name)?;
            }
            let rest = &segment[open + 1..];
            let close = rest.find(']')?;
            let index: usize = rest[..close].parse().ok()?;
            current = current.get(index)?;
        } else {
            current = current.get(segment)?;
        }
    }

    crate::jsonpath::scalar_string(current)
}

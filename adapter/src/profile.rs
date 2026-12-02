use std::collections::HashMap;
use std::path::Path;

use anyhow::{bail, Context, Result};
use serde::Deserialize;

#[derive(Debug, Clone, Deserialize)]
pub struct Profile {
    pub id: String,
    pub name: String,
    #[serde(default = "one")]
    pub version: u32,
    #[serde(default)]
    pub roles: Vec<String>,
    pub login: Login,
    pub inbound: Inbound,
    #[serde(default)]
    pub outbound: HashMap<String, Action>,
    #[serde(default)]
    pub media: Option<Media>,
    #[serde(default)]
    pub capabilities: Capabilities,
    #[serde(default)]
    pub policy: Policy,
    #[serde(default)]
    pub limits: Limits,
    #[serde(default)]
    pub costs: Option<serde_yaml::Value>,
    #[serde(default)]
    pub errors: HashMap<String, serde_json::Value>,
    #[serde(default)]
    pub health: Option<Health>,
    #[serde(default)]
    pub wizard: Vec<String>,
}

fn one() -> u32 {
    1
}

#[derive(Debug, Clone, Deserialize)]
pub struct Login {
    #[serde(rename = "type")]
    pub kind: String,
    #[serde(default)]
    pub token_ref: Option<String>,
    #[serde(default)]
    pub expiry_check: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Inbound {
    pub verify: Verify,
    #[serde(default)]
    pub handshake: Option<String>,
    #[serde(default)]
    pub events: Vec<EventRule>,
    #[serde(default)]
    pub ignore: Vec<String>,
    #[serde(default)]
    pub dedupe_key: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Verify {
    pub method: String,
    #[serde(default)]
    pub header: Option<String>,
    #[serde(default)]
    pub secret_ref: Option<String>,
    #[serde(default)]
    pub algorithm: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct EventRule {
    #[serde(rename = "match")]
    pub match_path: String,
    #[serde(rename = "type")]
    pub message_type: String,
    #[serde(default)]
    pub when: HashMap<String, serde_json::Value>,
    #[serde(default)]
    pub map: HashMap<String, serde_json::Value>,
    #[serde(default)]
    pub reply_context: Option<HashMap<String, serde_json::Value>>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Action {
    pub method: String,
    pub url: String,
    #[serde(default)]
    pub headers: HashMap<String, String>,
    #[serde(default)]
    pub body: serde_json::Value,
    #[serde(default)]
    pub response_id: Option<String>,
    /// Optional per-choice template used to expand `{choices}` without
    /// hardcoding any platform's quick-reply shape in the adapter.
    #[serde(default)]
    pub choice_template: Option<serde_json::Value>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Media {
    #[serde(default)]
    pub download: Option<Action>,
    #[serde(default)]
    pub max_bytes: Option<u64>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Capabilities {
    #[serde(default)]
    pub buttons: bool,
    #[serde(default)]
    pub voice: bool,
    #[serde(default)]
    pub images: bool,
    #[serde(default)]
    pub documents: bool,
    #[serde(default)]
    pub public_comments: bool,
    #[serde(default)]
    pub private_reply: bool,
    #[serde(default)]
    pub templates: bool,
    #[serde(default)]
    pub reports_typing: bool,
    #[serde(default)]
    pub typing_indicator: bool,
    #[serde(default = "default_max_text")]
    pub max_text: usize,
}

fn default_max_text() -> usize {
    2000
}

impl Default for Capabilities {
    fn default() -> Self {
        Self {
            buttons: false,
            voice: false,
            images: false,
            documents: false,
            public_comments: false,
            private_reply: false,
            templates: false,
            reports_typing: false,
            typing_indicator: false,
            max_text: default_max_text(),
        }
    }
}

#[derive(Debug, Clone, Deserialize)]
pub struct Policy {
    #[serde(default)]
    pub reply_window: ReplyWindow,
    #[serde(default)]
    pub outside_window: Vec<String>,
    #[serde(default)]
    pub human_agent_hours: Option<u32>,
    #[serde(default)]
    pub opt_in_required_for_business_initiated: bool,
    #[serde(default)]
    pub human_escalation_required: bool,
    #[serde(default)]
    pub automation_notice: bool,
    #[serde(default)]
    pub quiet_hours: Option<QuietHours>,
}

impl Default for Policy {
    fn default() -> Self {
        Self {
            reply_window: ReplyWindow::default(),
            outside_window: Vec::new(),
            human_agent_hours: None,
            opt_in_required_for_business_initiated: false,
            human_escalation_required: false,
            automation_notice: false,
            quiet_hours: None,
        }
    }
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct ReplyWindow {
    #[serde(default)]
    pub hours: Option<u32>,
    #[serde(default)]
    pub resets_on: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct QuietHours {
    pub start: String,
    pub end: String,
    pub timezone: String,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct Limits {
    #[serde(default)]
    pub requests_per_second: Option<u32>,
    #[serde(default)]
    pub messages_per_minute_per_customer: Option<u32>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Health {
    pub check: String,
    #[serde(default)]
    pub expect: Option<u16>,
    #[serde(default)]
    pub token_expiry_field: Option<String>,
}

#[derive(Clone, Debug, Default)]
pub struct ProfileStore {
    profiles: HashMap<String, Profile>,
}

impl ProfileStore {
    pub fn load_dir(dir: &str) -> Result<Self> {
        let mut profiles = HashMap::new();

        for entry in std::fs::read_dir(dir)
            .with_context(|| format!("reading profiles directory {dir}"))?
        {
            let path = entry?.path();
            if path.extension().and_then(|e| e.to_str()) != Some("yaml") {
                continue;
            }
            let file_name = path
                .file_name()
                .and_then(|f| f.to_str())
                .unwrap_or_default();
            if file_name.starts_with('_') {
                continue;
            }
            let profile = Self::load_file(&path)?;
            profiles.insert(profile.id.clone(), profile);
        }

        if profiles.is_empty() {
            bail!("no channel profiles found in {dir}");
        }
        Ok(Self { profiles })
    }

    fn load_file(path: &Path) -> Result<Profile> {
        let text = std::fs::read_to_string(path)
            .with_context(|| format!("reading {}", path.display()))?;

        // Reject any literal secret written into a profile.
        let raw: serde_yaml::Value = serde_yaml::from_str(&text)
            .with_context(|| format!("parsing {}", path.display()))?;
        check_no_secrets(&raw)?;

        let profile: Profile = serde_yaml::from_str(&text)
            .with_context(|| format!("deserializing {}", path.display()))?;
        Ok(profile)
    }

    pub fn get(&self, id: &str) -> Option<&Profile> {
        self.profiles.get(id)
    }

    pub fn ids(&self) -> Vec<String> {
        self.profiles.keys().cloned().collect()
    }
}

fn check_no_secrets(value: &serde_yaml::Value) -> Result<()> {
    match value {
        serde_yaml::Value::Mapping(mapping) => {
            for (key, value) in mapping {
                if let Some(key) = key.as_str() {
                    let is_secret_key = key == "secret_ref"
                        || key == "token_ref"
                        || key == "key_ref"
                        || key.ends_with("_secret")
                        || key.ends_with("_token")
                        || key.ends_with("_api_key");
                    if is_secret_key {
                        if let Some(text) = value.as_str() {
                            if !text.starts_with("secret://") {
                                bail!(
                                    "profile secret field `{key}` must be a secret:// reference, not a literal"
                                );
                            }
                        }
                    }
                }
                check_no_secrets(value)?;
            }
        }
        serde_yaml::Value::Sequence(sequence) => {
            for item in sequence {
                check_no_secrets(item)?;
            }
        }
        _ => {}
    }
    Ok(())
}

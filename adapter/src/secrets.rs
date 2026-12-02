use std::collections::HashMap;
use std::env;

/// Resolves `secret://...` references without ever storing secrets in profiles.
///
/// Resolution order:
///   1. an explicit known mapping (documented in `.env.example`),
///   2. `<LAST_SEGMENT_UPPER>` (e.g. `secret://shop/facebook_page_token`),
///   3. `<FULL_REF_UPPER_SNAKE>`.
#[derive(Clone, Debug, Default)]
pub struct SecretStore {
    map: HashMap<String, String>,
}

impl SecretStore {
    pub fn from_env() -> Self {
        let mut map = HashMap::new();

        let explicit = [
            ("secret://app/meta_app_secret", "META_APP_SECRET"),
            ("secret://shop/facebook_page_token", "META_PAGE_TOKEN"),
        ];
        for (reference, var) in explicit {
            if let Ok(value) = env::var(var) {
                map.insert(reference.to_string(), value);
            }
        }

        Self { map }
    }

    pub fn resolve(&self, reference: &str) -> Option<String> {
        if let Some(value) = self.map.get(reference) {
            return Some(value.clone());
        }

        let rest = reference.strip_prefix("secret://")?;
        let last = rest.rsplit('/').next().unwrap_or(rest);

        if let Ok(value) = env::var(to_env_name(last)) {
            return Some(value);
        }
        if let Ok(value) = env::var(to_env_name(rest)) {
            return Some(value);
        }
        None
    }
}

fn to_env_name(raw: &str) -> String {
    raw.chars()
        .map(|c| if c.is_ascii_alphanumeric() { c.to_ascii_uppercase() } else { '_' })
        .collect::<String>()
        .trim_matches('_')
        .to_string()
}

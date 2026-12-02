//! A tiny path resolver used by the profile mapping rules.
//!
//! Supported syntax:
//!   a.b.c        -> field access
//!   a[]          -> every item of the array at `a`
//!   a[0]         -> item 0 of the array at `a`
//!   a.b | c.d    -> first non-null fallback (used by `resolve_spec`)
//!
//! Deliberately small: profiles describe simple JSON shapes. Anything more
//! unusual uses a reviewed transform hook (doc 11 section 11.9).

use serde_json::Value;

#[derive(Debug, Clone, Copy)]
enum Access {
    Field,
    All,
    Index(usize),
}

pub fn resolve_list(root: &Value, path: &str) -> Vec<Value> {
    let mut current: Vec<&Value> = vec![root];

    for segment in path.split('.') {
        if segment.is_empty() {
            continue;
        }
        let (name, access) = parse_segment(segment);
        let mut next: Vec<&Value> = Vec::new();

        for value in &current {
            let base = if name.is_empty() {
                Some(*value)
            } else {
                value.get(name)
            };
            let Some(base) = base else { continue };

            match access {
                Access::Field => next.push(base),
                Access::All => {
                    if let Some(items) = base.as_array() {
                        next.extend(items.iter());
                    }
                }
                Access::Index(index) => {
                    if let Some(items) = base.as_array() {
                        if let Some(item) = items.get(index) {
                            next.push(item);
                        }
                    }
                }
            }
        }

        current = next;
        if current.is_empty() {
            break;
        }
    }

    current.into_iter().cloned().collect()
}

pub fn resolve_one(root: &Value, path: &str) -> Option<Value> {
    resolve_list(root, path).into_iter().next()
}

/// Resolve a mapping spec: `literal:...`, a path, or `a | b` fallbacks.
pub fn resolve_spec(root: &Value, spec: &Value) -> Option<Value> {
    match spec {
        Value::String(text) => {
            if let Some(literal) = text.strip_prefix("literal:") {
                return Some(Value::String(literal.to_string()));
            }
            for candidate in text.split(" | ") {
                if let Some(value) = resolve_one(root, candidate.trim()) {
                    if !value.is_null() {
                        return Some(value);
                    }
                }
            }
            None
        }
        Value::Null => None,
        other => Some(other.clone()),
    }
}

pub fn scalar_string(value: &Value) -> Option<String> {
    match value {
        Value::String(s) => Some(s.clone()),
        Value::Number(n) => Some(n.to_string()),
        Value::Bool(b) => Some(b.to_string()),
        _ => None,
    }
}

fn parse_segment(segment: &str) -> (&str, Access) {
    if let Some(open) = segment.find('[') {
        let name = &segment[..open];
        let rest = &segment[open + 1..];
        if let Some(close) = rest.find(']') {
            let inner = &rest[..close];
            if inner.is_empty() {
                return (name, Access::All);
            }
            if let Ok(index) = inner.parse::<usize>() {
                return (name, Access::Index(index));
            }
        }
        (name, Access::Field)
    } else {
        (segment, Access::Field)
    }
}

use hmac::{Hmac, Mac};
use sha2::Sha256;

/// Verify an `X-Hub-Signature-256` style header (`sha256=<hex>`).
pub fn verify_hmac_sha256(secret: &str, header: &str, body: &[u8]) -> bool {
    let Some(expected_hex) = header.strip_prefix("sha256=") else {
        return false;
    };
    let Ok(mut mac) = Hmac::<Sha256>::new_from_slice(secret.as_bytes()) else {
        return false;
    };
    mac.update(body);
    let computed = hex::encode(mac.finalize().into_bytes());
    constant_time_eq(computed.as_bytes(), expected_hex.as_bytes())
}

fn constant_time_eq(left: &[u8], right: &[u8]) -> bool {
    if left.len() != right.len() {
        return false;
    }
    left.iter()
        .zip(right)
        .fold(0u8, |acc, (a, b)| acc | (a ^ b))
        == 0
}

use anyhow::Result;
use redis::aio::MultiplexedConnection;

const DEDUPE_TTL_SECONDS: u64 = 86_400;

/// Returns true when this message id has not been seen before.
pub async fn is_new(conn: &mut MultiplexedConnection, key: &str) -> Result<bool> {
    let result: Option<String> = redis::cmd("SET")
        .arg(key)
        .arg("1")
        .arg("NX")
        .arg("EX")
        .arg(DEDUPE_TTL_SECONDS)
        .query_async(conn)
        .await?;
    Ok(result.is_some())
}

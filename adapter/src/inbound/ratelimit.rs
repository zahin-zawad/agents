use anyhow::Result;
use redis::aio::MultiplexedConnection;

const WINDOW_SECONDS: u64 = 60;

/// Fixed-window per-customer rate limit (default 20 messages/minute).
pub async fn allow(conn: &mut MultiplexedConnection, key: &str, limit: u32) -> Result<bool> {
    let count: i64 = redis::cmd("INCR").arg(key).query_async(conn).await?;
    if count == 1 {
        let _: i64 = redis::cmd("EXPIRE")
            .arg(key)
            .arg(WINDOW_SECONDS)
            .query_async(conn)
            .await?;
    }
    Ok(count <= i64::from(limit))
}

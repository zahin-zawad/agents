use anyhow::Result;
use redis::aio::MultiplexedConnection;
use serde::Serialize;

pub async fn ensure_group(
    conn: &mut MultiplexedConnection,
    stream: &str,
    group: &str,
) -> Result<()> {
    let result: redis::RedisResult<()> = redis::cmd("XGROUP")
        .arg("CREATE")
        .arg(stream)
        .arg(group)
        .arg("0")
        .arg("MKSTREAM")
        .query_async(conn)
        .await;

    match result {
        Ok(_) => Ok(()),
        Err(error) if error.to_string().contains("BUSYGROUP") => Ok(()),
        Err(error) => Err(error.into()),
    }
}

pub async fn xadd_json<T: Serialize>(
    conn: &mut MultiplexedConnection,
    stream: &str,
    field: &str,
    value: &T,
) -> Result<String> {
    let json = serde_json::to_string(value)?;
    let id: String = redis::cmd("XADD")
        .arg(stream)
        .arg("MAXLEN")
        .arg("~")
        .arg(100_000)
        .arg("*")
        .arg(field)
        .arg(json)
        .query_async(conn)
        .await?;
    Ok(id)
}

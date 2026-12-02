import { useCallback, useEffect, useMemo, useState } from "react";
import { api, getToken, setToken } from "./api.js";

const TABS = ["overview", "inbox", "orders", "products", "alerts"];
const LEVEL_LABEL = { 1: "Calm", 2: "Concerned", 3: "Frustrated", 4: "Angry", 5: "Critical" };
const ORDER_STATUS = ["confirmed", "packed", "shipped", "delivered", "cancelled", "hold"];

function time(value) {
  if (!value) return "";
  return new Date(value).toLocaleString();
}

function Badge({ level }) {
  return (
    <span className={`badge level-${level || 1}`}>
      {LEVEL_LABEL[level || 1] || "Calm"}
    </span>
  );
}

function Card({ title, children }) {
  return (
    <section className="card">
      <h3>{title}</h3>
      {children}
    </section>
  );
}

function Overview({ data }) {
  if (!data) return <p className="muted">Loading…</p>;
  return (
    <>
      <div className="grid">
        <Card title="Orders today">
          <strong className="big">{data.orders_today}</strong>
          <p className="muted">{data.revenue_today} taka</p>
        </Card>
        <Card title="Messages today">
          <strong className="big">{data.messages_today}</strong>
        </Card>
        <Card title="Open drafts">
          <strong className="big">{data.open_drafts}</strong>
        </Card>
        <Card title="Waiting for a human">
          <strong className="big">{data.waiting_for_human}</strong>
        </Card>
      </div>
      <div className="grid two">
        <Card title="Hot conversations">
          {data.hot.length === 0 && <p className="muted">No hot conversations.</p>}
          <ul className="plain">
            {data.hot.map((row) => (
              <li key={row.conversation_id}>
                <Badge level={row.level} /> <code>{row.conversation_id}</code>
                <span className="muted"> score {row.score}</span>
              </li>
            ))}
          </ul>
        </Card>
        <Card title="Recent orders">
          {data.recent_orders.length === 0 && <p className="muted">No orders yet.</p>}
          <ul className="plain">
            {data.recent_orders.map((order) => (
              <li key={order.id}>
                <strong>{order.id}</strong> — {order.total} taka{" "}
                <span className="muted">{order.status} · {time(order.created_at)}</span>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  );
}

function Inbox({ conversations, onRefresh }) {
  const [selected, setSelected] = useState(null);
  const [messages, setMessages] = useState([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);

  const conversation = conversations.find((row) => row.id === selected);

  const loadMessages = useCallback(async (id) => {
    if (!id) return;
    setMessages(await api.messages(id));
  }, []);

  useEffect(() => {
    loadMessages(selected);
  }, [selected, loadMessages]);

  async function send() {
    if (!draft.trim() || !selected) return;
    setBusy(true);
    try {
      await api.reply(selected, draft.trim());
      setDraft("");
      await loadMessages(selected);
    } catch (error) {
      alert(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function takeOver(mode) {
    if (!selected) return;
    await api.setMode(selected, mode);
    onRefresh();
  }

  return (
    <div className="inbox">
      <div className="conversation-list">
        {conversations.length === 0 && <p className="muted">No conversations yet.</p>}
        {conversations.map((row) => (
          <button
            key={row.id}
            className={`conversation ${row.id === selected ? "active" : ""}`}
            onClick={() => setSelected(row.id)}
          >
            <div className="row">
              <strong>{row.customer.name}</strong>
              <Badge level={row.level} />
            </div>
            <div className="row muted">
              <span>{row.channel}</span>
              <span>{row.mode}</span>
            </div>
            <p className="snippet">{row.last_message?.text || "No messages yet"}</p>
            <small className="muted">{time(row.last_message_at)}</small>
          </button>
        ))}
      </div>

      <div className="conversation-body">
        {!conversation && <p className="muted">Select a conversation.</p>}
        {conversation && (
          <>
            <header className="conversation-header">
              <div>
                <strong>{conversation.customer.name}</strong>
                <div className="muted">{conversation.id}</div>
              </div>
              <div className="actions">
                <Badge level={conversation.level} />
                <button onClick={() => takeOver("human")} className="ghost">
                  Take over
                </button>
                <button onClick={() => takeOver("auto")} className="ghost">
                  Hand back
                </button>
              </div>
            </header>

            <div className="messages">
              {messages.map((message) => (
                <div key={message.id} className={`message ${message.direction}`}>
                  <p>{message.text}</p>
                  <small>{time(message.at)}</small>
                </div>
              ))}
            </div>

            <div className="composer">
              <textarea
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                placeholder="Reply as the shop (sent through the adapter)…"
                rows={3}
              />
              <button disabled={busy || !draft.trim()} onClick={send}>
                Send reply
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function Orders({ orders, onRefresh }) {
  async function update(id, patch) {
    await api.updateOrder(id, patch);
    onRefresh();
  }
  return (
    <table>
      <thead>
        <tr>
          <th>Order</th>
          <th>Customer</th>
          <th>Items</th>
          <th>Total</th>
          <th>Status</th>
          <th>Call</th>
          <th>Created</th>
        </tr>
      </thead>
      <tbody>
        {orders.map((order) => (
          <tr key={order.id}>
            <td>
              <strong>{order.id}</strong>
              <div className="muted">{order.channel}</div>
            </td>
            <td>
              {order.name}
              <div className="muted">{order.phone}</div>
              <div className="muted small">{order.address}</div>
            </td>
            <td>
              {order.items.map((item, index) => (
                <div key={index}>
                  {item.product} {item.size} {item.color} × {item.quantity}
                </div>
              ))}
            </td>
            <td>{order.total} taka</td>
            <td>
              <select
                value={order.status}
                onChange={(event) => update(order.id, { status: event.target.value })}
              >
                {ORDER_STATUS.map((status) => (
                  <option key={status} value={status}>
                    {status}
                  </option>
                ))}
              </select>
            </td>
            <td>
              <input
                defaultValue={order.call_result || ""}
                placeholder="confirmed / unreachable"
                onBlur={(event) => update(order.id, { call_result: event.target.value })}
              />
            </td>
            <td className="muted small">{time(order.created_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Products({ products }) {
  return (
    <table>
      <thead>
        <tr>
          <th>Product</th>
          <th>Price</th>
          <th>Category</th>
          <th>Variants</th>
        </tr>
      </thead>
      <tbody>
        {products.map((product) => (
          <tr key={product.id}>
            <td>
              <strong>{product.name}</strong>
              <div className="muted small">{(product.other_names || []).join(", ")}</div>
            </td>
            <td>{product.price} taka</td>
            <td>{product.category}</td>
            <td>
              {product.variants.map((variant) => (
                <div key={variant.id} className="muted small">
                  {variant.size} {variant.color} — available {variant.available} (stock{" "}
                  {variant.stock})
                </div>
              ))}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Alerts({ notifications }) {
  return (
    <ul className="plain">
      {notifications.length === 0 && <p className="muted">No alerts yet.</p>}
      {notifications.map((row) => (
        <li key={row.id} className="notification">
          <strong>{row.type}</strong>
          <span className="muted"> {time(row.created_at)}</span>
          <pre>{JSON.stringify(row.payload, null, 2)}</pre>
          {row.error && <p className="error">{row.error}</p>}
        </li>
      ))}
    </ul>
  );
}

export default function App() {
  const [tab, setTab] = useState("overview");
  const [token, setTokenState] = useState(getToken());
  const [overview, setOverview] = useState(null);
  const [conversations, setConversations] = useState([]);
  const [orders, setOrders] = useState([]);
  const [products, setProducts] = useState([]);
  const [notifications, setNotifications] = useState([]);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);

  const load = useCallback(async () => {
    try {
      setError("");
      if (tab === "overview") setOverview(await api.overview());
      if (tab === "inbox") setConversations(await api.conversations());
      if (tab === "orders") setOrders(await api.orders());
      if (tab === "products") setProducts(await api.products());
      if (tab === "alerts") setNotifications(await api.notifications());
      setLoaded(true);
    } catch (caught) {
      setError(caught.message);
    }
  }, [tab]);

  useEffect(() => {
    load();
    const timer = setInterval(load, 15000);
    return () => clearInterval(timer);
  }, [load]);

  const counts = useMemo(
    () => ({ orders: orders.length, conversations: conversations.length }),
    [orders.length, conversations.length]
  );

  return (
    <div className="app">
      <header className="topbar">
        <div>
          <h1>Shop Assistant</h1>
          <p className="muted">Automated sales, batched conversations, saved orders.</p>
        </div>
        <div className="auth">
          <input
            type="password"
            placeholder="Dashboard token"
            value={token}
            onChange={(event) => setTokenState(event.target.value)}
          />
          <button
            onClick={() => {
              setToken(token);
              setLoaded(false);
              load();
            }}
          >
            Apply
          </button>
        </div>
      </header>

      <nav className="tabs">
        {TABS.map((name) => (
          <button
            key={name}
            className={name === tab ? "active" : ""}
            onClick={() => setTab(name)}
          >
            {name}
            {name === "inbox" && counts.conversations ? ` (${counts.conversations})` : ""}
            {name === "orders" && counts.orders ? ` (${counts.orders})` : ""}
          </button>
        ))}
        <button className="ghost" onClick={load}>
          Refresh
        </button>
      </nav>

      {error && <p className="error">API error: {error}</p>}
      {!loaded && !error && <p className="muted">Loading…</p>}

      <main>
        {tab === "overview" && <Overview data={overview} />}
        {tab === "inbox" && <Inbox conversations={conversations} onRefresh={load} />}
        {tab === "orders" && <Orders orders={orders} onRefresh={load} />}
        {tab === "products" && <Products products={products} />}
        {tab === "alerts" && <Alerts notifications={notifications} />}
      </main>
    </div>
  );
}

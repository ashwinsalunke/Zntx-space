import React, { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ArrowRight, Download, ShieldCheck } from "lucide-react";
import BrandLogo from "./Brand.jsx";
import { betaAccount, clearBetaBrowserState, configureBetaAccount } from "./workspace-scope.js";
import "./beta-access.css";

const number = new Intl.NumberFormat();
const usd = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 6 });
const labels = {
  researchDaily: "Research sessions per day", geminiDaily: "Gemini requests per account per day",
  globalGeminiDaily: "Gemini requests across the beta per day", uploadsDaily: "Files per day",
  geminiTokensDaily: "Gemini token budget per account per day", globalGeminiTokensDaily: "Gemini token budget across the beta per day",
  fileBytes: "Upload size in bytes", storageBytes: "Lifetime ingest budget in bytes",
  scienceActive: "Active scientific jobs per account", dockingDaily: "Docking submissions per day",
  externalDaily: "Provider requests per account per day", globalExternalDaily: "Provider requests across the beta per day",
};

async function betaFetch(path, method = "GET", body) {
  const response = await fetch("/api/beta/" + path, {
    method, headers: { "Content-Type": "application/json" }, credentials: "same-origin",
    body: body == null ? undefined : JSON.stringify(body),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw Error(result.error || "The beta service is temporarily unavailable.");
  return result;
}

async function betaSession() {
  const result = await betaFetch("session");
  if (typeof result.enabled !== "boolean") throw Error("The beta service is temporarily unavailable.");
  return result;
}

function changed(event) {
  if (!("BroadcastChannel" in window)) return;
  const channel = new BroadcastChannel("scrapetx-beta-access");
  channel.postMessage(event);
  channel.close();
}

async function endSession(method) {
  await method();
  clearBetaBrowserState();
  changed("signed-out");
  window.location.replace("/");
}

function SignIn() {
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  async function submit(event) {
    event.preventDefault();
    const action = event.nativeEvent.submitter?.value || "verify";
    setBusy(action); setError(""); setNotice("");
    try {
      if (action === "code") {
        await betaFetch("code", "POST", { email });
        setNotice("If this address has an active beta account, a code is on its way. New researchers can use the code in their invitation.");
      } else {
        await betaFetch("verify", "POST", { email, code });
        changed("signed-in");
        window.location.reload();
      }
    } catch (failure) { setError(failure.message); }
    finally { setBusy(""); }
  }
  return <main className="beta-access">
    <header><BrandLogo /></header>
    <section className="beta-access-card">
      <h1>Sign in to the private beta</h1>
      <p>Use the email address and one-time code from your invitation. Returning researchers can request a new code.</p>
      <form onSubmit={submit}>
        <label className="field-label">Email address<input type="email" autoComplete="email" required maxLength={254}
          value={email} onChange={event => setEmail(event.target.value)} /></label>
        <label className="field-label">Email code<input type="text" autoComplete="one-time-code" inputMode="numeric"
          pattern="[0-9]{6}" maxLength={6} required value={code} onChange={event => setCode(event.target.value.trim())} /></label>
        <div className="beta-access-buttons">
          <button className="btn primary" type="submit" value="verify" disabled={!!busy}>Sign in <ArrowRight size={16} aria-hidden="true" /></button>
          <button className="btn" type="submit" value="code" formNoValidate disabled={!!busy || !email.includes("@")}>
            {busy === "code" ? "Requesting code…" : "Email me a code"}</button>
        </div>
      </form>
      {notice && <p role="status">{notice}</p>}
      {error && <p className="beta-access-error" role="alert">{error}</p>}
      <small>For research use. Use public or synthetic data during the beta.</small>
    </section>
  </main>;
}

export function BetaGate({ children }) {
  const [session, setSession] = useState(null);
  const [error, setError] = useState("");
  function load() {
    setError("");
    return betaSession().then(value => {
      configureBetaAccount(value.account);
      setSession(value);
    }).catch(failure => setError(failure.message));
  }
  useEffect(() => { void load(); }, []);
  useEffect(() => {
    if (!session?.enabled) return;
    let channel;
    const refresh = () => window.location.reload();
    const expire = () => {
      clearBetaBrowserState();
      refresh();
    };
    const verify = async () => {
      if (!document.hidden && session.account) {
        const result = await betaSession().catch(() => null);
        if (result && result.account?.id !== session.account.id) expire();
      }
    };
    if ("BroadcastChannel" in window) {
      channel = new BroadcastChannel("scrapetx-beta-access");
      channel.onmessage = ({ data }) => {
        if (data === "signed-in" || data === "signed-out") expire();
      };
    }
    window.addEventListener("beta-sign-in", expire);
    window.addEventListener("focus", verify);
    const interval = setInterval(verify, 30_000);
    return () => {
      channel?.close();
      clearInterval(interval);
      window.removeEventListener("beta-sign-in", expire);
      window.removeEventListener("focus", verify);
    };
  }, [session]);
  if (error) return <main className="beta-access">
    <section className="beta-access-card"><h1>Workspace unavailable</h1><p role="alert">{error}</p>
      <button className="btn" onClick={load}>Retry</button></section>
  </main>;
  if (!session) return <main className="beta-access"><p role="status">Opening ScrapeTx…</p></main>;
  if (session.enabled && !session.account) return <SignIn />;
  return children;
}

function Usage({ value, aggregate = false }) {
  if (!value) return null;
  const { counts, gemini, limits } = value;
  const rows = [
    ["Research session requests", counts.researchDaily, aggregate ? null : limits.researchDaily],
    ["Gemini requests sent or attempted", counts.geminiDaily, aggregate ? limits.globalGeminiDaily : limits.geminiDaily],
    ["Gemini tokens used or reserved", counts.geminiTokensDaily, aggregate ? limits.globalGeminiTokensDaily : limits.geminiTokensDaily],
    ["External provider requests", counts.externalDaily, aggregate ? limits.globalExternalDaily : limits.externalDaily],
    ["File submissions", counts.uploadsDaily, aggregate ? null : limits.uploadsDaily],
    ["Docking submissions", counts.dockingDaily, aggregate ? null : limits.dockingDaily],
    ["Lifetime admitted bytes", counts.storageBytes, aggregate ? null : limits.storageBytes],
  ];
  return <section className="beta-access-pane"><h2>Resource usage</h2>
    <p>Daily limits reset at midnight UTC. Ingest usage includes accepted submissions and retries.</p>
    <dl className="beta-usage">{rows.map(([label, count, limit]) => <div key={label}>
      <dt>{label}</dt><dd>{number.format(count || 0)}{limit == null ? "" : " / " + number.format(limit)}</dd>
    </div>)}</dl>
    <p>Gemini reported token counts for {number.format(gemini.tokenReceipts)} requests.
      {" "}{number.format(gemini.inputTokens)} input, {number.format(gemini.outputTokens)} output
      and {number.format(gemini.reasoningTokens)} reasoning tokens.</p>
    <p>Estimated Gemini cost {gemini.estimatedUsd == null ? "unavailable" : usd.format(gemini.estimatedUsd)}
      {gemini.pricedReceipts ? " across " + gemini.pricedReceipts + " priced requests" : ""}.</p>
  </section>;
}

function Account({ value, onDelete, busy }) {
  const [confirm, setConfirm] = useState("");
  const account = betaAccount();
  return <>
    <section className="beta-access-pane"><h2>Signed in as</h2><p>{account.email}</p>
      <div className="beta-access-buttons">
        <a className="btn" href="/api/beta/account/export"><Download size={16} aria-hidden="true" /> Download account archive</a>
        {account.role === "admin" && <Link className="btn" to="/beta/admin">Manage private beta</Link>}
      </div>
    </section>
    <Usage value={value} />
    <section className="beta-access-pane"><h2>Delete your account</h2>
      <p>Request deletion after downloading any work you need. This ends your sessions and queues removal from active storage.</p>
      <form onSubmit={event => { event.preventDefault(); onDelete(confirm); }}>
        <label className="field-label">Confirm your email address<input type="email" value={confirm}
          onChange={event => setConfirm(event.target.value)} required /></label>
        <button className="btn beta-delete" disabled={busy || confirm !== account.email}>Request account deletion</button>
      </form>
    </section>
  </>;
}

function Admin({ value, save, busy }) {
  const [email, setEmail] = useState("");
  const [limits, setLimits] = useState(() => value.usage.limits);
  return <>
    <section className="beta-access-pane"><h2>System health</h2>
      <p>Supabase {value.health.database ? "ready" : "unavailable"} · Scientific service {value.health.scientific ? "ready" : "unavailable"}
        {" · Compatibility service " + (value.health.compatibility ? "ready" : "unavailable")}
        {" · "}{number.format(Math.round(value.health.freeBytes / (1024 ** 3)))} GiB free on the workspace filesystem</p>
    </section>
    <section className="beta-access-pane"><h2>Invitations</h2>
      <form className="beta-invite-form" onSubmit={async event => {
        event.preventDefault();
        if (await save("admin/invitations", "POST", { email }, "Invitation sent.")) setEmail("");
      }}>
        <label className="field-label">Researcher email<input type="email" value={email} required
          onChange={event => setEmail(event.target.value)} /></label>
        <button className="btn primary" disabled={busy}>Send invitation</button>
      </form>
      <ul className="beta-admin-list">{value.invitations.map(invite => <li key={invite.email}><span>{invite.email}<small>{invite.state}</small></span>
        {["pending", "sent"].includes(invite.state) && <button className="btn" disabled={busy}
          onClick={() => save("admin/invitations", "DELETE", { email: invite.email }, "Invitation revoked.")}>
          Revoke<span className="sr-only"> invitation for {invite.email}</span></button>}</li>)}</ul>
    </section>
    <section className="beta-access-pane"><h2>Accounts</h2>
      <ul className="beta-admin-list">{value.accounts.map(account => <li key={account.id}>
        <span>{account.email}<small>{account.role} · {account.status.replaceAll("_", " ")}</small></span>
        {account.role === "researcher" && ["active", "disabled"].includes(account.status) &&
          <button className="btn" disabled={busy}
            onClick={() => save("admin/accounts", "PATCH", { id: account.id, status: account.status === "active" ? "disabled" : "active" }, "Account updated.")}>
            {account.status === "active" ? "Disable" : "Enable"}<span className="sr-only"> {account.email}</span></button>}
      </li>)}</ul>
    </section>
    <Usage value={value.usage} aggregate />
    <section className="beta-access-pane"><h2>Usage limits</h2>
      <form onSubmit={event => {
        event.preventDefault();
        void save("admin/limits", "PUT", Object.fromEntries(Object.entries(limits).map(([key, count]) => [key, Number(count)])), "Limits updated.");
      }}>
        <div className="beta-limit-grid">{Object.entries(limits).map(([key, count]) => <label key={key} className="field-label">
          {labels[key]}<input type="number" min="0" step="1" required value={count}
            onChange={event => setLimits({ ...limits, [key]: event.target.value })} />
        </label>)}</div>
        <button className="btn primary" disabled={busy}>Save limits</button>
      </form>
    </section>
  </>;
}

export default function BetaAccountPage() {
  const account = betaAccount();
  const admin = useLocation().pathname === "/beta/admin" && account?.role === "admin";
  const [value, setValue] = useState(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const endpoint = admin ? "admin/status" : "usage";
  async function refresh() {
    try { setValue(await betaFetch(endpoint)); }
    catch (failure) { setError(failure.message); }
  }
  useEffect(() => { void refresh(); }, [endpoint]);
  async function save(path, method, body, message) {
    setBusy(true); setNotice(""); setError("");
    try {
      await betaFetch(path, method, body);
      await refresh();
      setNotice(message);
      return true;
    } catch (failure) { setError(failure.message); return false; }
    finally { setBusy(false); }
  }
  async function signOut(confirm) {
    setBusy(true); setError("");
    try {
      await endSession(() => confirm
        ? betaFetch("account", "DELETE", { confirm })
        : betaFetch("logout", "POST"));
    } catch (failure) { setError(failure.message); setBusy(false); }
  }
  if (!account) return <section className="page"><h1>Private beta account</h1><Link to="/">Back to workspace</Link></section>;
  return <section className="page beta-account-page">
    <header><h1><ShieldCheck aria-hidden="true" /> {admin ? "Private beta administration" : "Your beta account"}</h1>
      <div className="beta-access-buttons">
        {admin && <Link className="btn" to="/beta/account">My account</Link>}
        <button type="button" className="btn" onClick={() => signOut()} disabled={busy}>Sign out</button>
      </div></header>
    {notice && <p role="status">{notice}</p>}
    {error && <p className="beta-access-error" role="alert">{error}</p>}
    {!value && !error && <p role="status">Loading account details…</p>}
    {admin ? value?.health && <Admin value={value} save={save} busy={busy} />
      : <Account value={value?.counts ? value : null} onDelete={signOut} busy={busy} />}
  </section>;
}

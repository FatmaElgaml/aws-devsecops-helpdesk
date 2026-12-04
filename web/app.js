"use strict";
/* Simple front end for the helpdesk API. No framework, no innerHTML: every value is
   written with textContent, so ticket text can never run as script (XSS). The ID token
   lives in sessionStorage only (cleared when the tab closes). Sign-in uses the Cognito
   Hosted UI with the authorization-code flow and PKCE; the app holds no secret. */

const CFG = window.HELPDESK_CONFIG;
const REDIRECT = location.origin + location.pathname.replace(/index\.html$/, "");
const STATUS_NEXT = { OPEN: ["IN_PROGRESS", "CLOSED"], IN_PROGRESS: ["RESOLVED"], RESOLVED: ["IN_PROGRESS", "CLOSED"], CLOSED: [] };
const FILE_TYPES = { png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", pdf: "application/pdf", txt: "text/plain", log: "text/plain" };

const app = document.getElementById("app");
const who = document.getElementById("who");
let me = null;          // { email, role, queue }
let nextToken = null;   // list pagination

/* ---------- tiny DOM helpers ---------- */
function el(tag, props, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v);
  }
  for (const kid of kids.flat()) n.append(kid instanceof Node ? kid : document.createTextNode(String(kid ?? "")));
  return n;
}
const badge = (t) => el("span", { class: "badge " + t }, t);
const when = (iso) => (iso ? new Date(iso).toLocaleString() : "");
function show(...nodes) { app.replaceChildren(...nodes); }
function flash(host, text, ok) {
  host.querySelectorAll(".msg").forEach((m) => m.remove());
  host.prepend(el("p", { class: "msg " + (ok ? "ok" : "err") }, text));
}

/* ---------- sign-in (Cognito Hosted UI, PKCE) ---------- */
const b64url = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const rand = (n) => b64url(crypto.getRandomValues(new Uint8Array(n)));

async function login() {
  const verifier = rand(48), state = rand(16);
  const challenge = b64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
  sessionStorage.setItem("pkce", JSON.stringify({ verifier, state }));
  const q = new URLSearchParams({
    response_type: "code", client_id: CFG.clientId, redirect_uri: REDIRECT, scope: "openid email profile",
    state, code_challenge: challenge, code_challenge_method: "S256",
  });
  location.assign(CFG.cognitoDomain + "/oauth2/authorize?" + q);
}

async function finishLogin(code, state) {
  const saved = JSON.parse(sessionStorage.getItem("pkce") || "null");
  sessionStorage.removeItem("pkce");
  if (!saved || saved.state !== state) throw new Error("Sign-in check failed. Please try again.");
  const res = await fetch(CFG.cognitoDomain + "/oauth2/token", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ grant_type: "authorization_code", client_id: CFG.clientId, code, redirect_uri: REDIRECT, code_verifier: saved.verifier }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.id_token) throw new Error("Sign-in failed.");
  sessionStorage.setItem("idToken", data.id_token);
}

function logout() {
  sessionStorage.clear();
  if (CFG.devMode) return location.reload();
  const q = new URLSearchParams({ client_id: CFG.clientId, logout_uri: REDIRECT });
  location.assign(CFG.cognitoDomain + "/logout?" + q);
}

function readUser(token) {
  // Display only. The API validates the token itself on every call.
  try {
    const p = JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
    if (p.exp * 1000 < Date.now()) return null;
    const groups = p["cognito:groups"] || [];
    return { email: p.email, role: groups[0] || "none", queue: p["custom:queue"] || "" };
  } catch { return null; }
}

/* ---------- API ---------- */
async function api(path, method = "GET", body) {
  const res = await fetch(CFG.apiBase + path, {
    method,
    headers: { Authorization: sessionStorage.getItem("idToken") || "", ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) { sessionStorage.removeItem("idToken"); throw new Error("Your session expired. Please sign in again."); }
  if (!res.ok) throw new Error((data.message || "Request failed") + " (" + res.status + ")" + (data.requestId ? " ref " + data.requestId : ""));
  return data;
}

/* ---------- views ---------- */
/* Local practice mode only (scripts/local_server.py sets devMode). Never present in the deployed config.js. */
async function devLogin(email, group, queue) {
  // The same e-mail always gives the same user id, so a person keeps seeing their own tickets.
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(email.toLowerCase())));
  const hex = [...hash.slice(0, 16)].map((b) => b.toString(16).padStart(2, "0")).join("");
  const sub = hex.slice(0, 8) + "-" + hex.slice(8, 12) + "-4" + hex.slice(13, 16) + "-8" + hex.slice(17, 20) + "-" + hex.slice(20, 32);
  const part = (o) => btoa(JSON.stringify(o)).replace(/=+$/, "");
  const payload = { sub, email, "cognito:groups": [group], "custom:queue": queue, exp: Math.floor(Date.now() / 1000) + 3000 };
  sessionStorage.setItem("idToken", part({ alg: "none" }) + "." + part(payload) + ".local");
  location.reload();
}

function viewDevLogin() {
  const email = el("input", { type: "email", placeholder: "name@example.com" });
  const role = el("select", {}, el("option", { value: "Employees" }, "Employee"), el("option", { value: "Agents" }, "Agent"), el("option", { value: "Admins" }, "Admin"));
  const queue = el("select", {}, ...["HARDWARE", "SOFTWARE", "NETWORK", "ACCESS"].map((q) => el("option", { value: q }, q)));
  const queueBox = el("div", {}, el("label", {}, "Queue (agents only)"), queue);
  queueBox.style.display = "none";
  role.addEventListener("change", () => { queueBox.style.display = role.value === "Agents" ? "" : "none"; });
  const err = el("p", { class: "msg err" }, "Enter an e-mail address.");
  err.style.display = "none";
  const go = el("button", { onclick: () => {
    if (!email.value.includes("@")) { err.style.display = ""; return; }
    devLogin(email.value.trim(), role.value, role.value === "Agents" ? queue.value : "");
  } }, "Enter");
  const quick = [["alice@example.com", "Employees", "", "Alice"], ["bob@example.com", "Employees", "", "Bob"],
    ["hw-agent@example.com", "Agents", "HARDWARE", "Agent HARDWARE"], ["acc-agent@example.com", "Agents", "ACCESS", "Agent ACCESS"], ["admin@example.com", "Admins", "", "Admin"]];
  show(el("div", { class: "card" }, el("h2", {}, "Local practice mode"), err,
    el("label", {}, "E-mail"), email, el("label", {}, "Role"), role, queueBox, el("p", {}, go)),
    el("div", { class: "card" }, el("h2", {}, "Quick users"),
      el("div", { class: "row" }, ...quick.map((u) => el("button", { class: "secondary", onclick: () => devLogin(u[0], u[1], u[2]) }, u[3])))));
}

function viewLogin(error) {
  if (CFG.devMode) return viewDevLogin();
  show(el("div", { class: "card" },
    el("h2", {}, "Sign in"),
    error ? el("p", { class: "msg err" }, error) : "",
    el("p", { class: "muted" }, "You sign in on the secure Cognito page (with MFA). This site never sees your password."),
    el("button", { onclick: login }, "Sign in")));
}

async function viewList() {
  nextToken = null;
  const statusSel = el("select", {}, el("option", { value: "" }, "All statuses"), ...Object.keys(STATUS_NEXT).map((s) => el("option", { value: s }, s)));
  const tbody = el("tbody");
  const more = el("button", { class: "secondary small" }, "Load more");
  const listCard = el("div", { class: "card" },
    el("div", { class: "row between" }, el("h2", {}, me.role === "Employees" ? "My tickets" : me.role === "Agents" ? "Tickets in my queue" : "All tickets"),
      el("div", { class: "row" }, statusSel, el("button", { class: "secondary small", onclick: () => load(true) }, "Refresh"))),
    el("table", {}, el("thead", {}, el("tr", {}, ...["Title", "Queue", "Priority", "Status", "Created"].map((h) => el("th", {}, h)))), tbody),
    el("p", {}, more));

  async function load(reset) {
    if (reset) { nextToken = null; tbody.replaceChildren(); }
    try {
      const q = new URLSearchParams();
      if (statusSel.value) q.set("status", statusSel.value);
      if (nextToken) q.set("nextToken", nextToken);
      const data = await api("/tickets" + (q.toString() ? "?" + q : ""));
      for (const t of data.tickets || []) {
        tbody.append(el("tr", { class: "click", onclick: () => viewTicket(t.ticketId) },
          el("td", {}, t.title), el("td", {}, t.queue), el("td", {}, badge(t.priority)), el("td", {}, badge(t.status)), el("td", {}, when(t.createdAt))));
      }
      if (!tbody.children.length) tbody.append(el("tr", {}, el("td", { colspan: "5", class: "muted" }, "No tickets.")));
      nextToken = data.nextToken || null;
      more.style.display = nextToken ? "" : "none";
    } catch (e) { flash(listCard, e.message, false); }
  }
  more.addEventListener("click", () => load(false));
  statusSel.addEventListener("change", () => load(true));

  const nodes = [];
  if (me.role === "Employees") nodes.push(newTicketForm(() => load(true)));
  nodes.push(listCard);
  show(...nodes);
  await load(true);
}

function newTicketForm(onCreated) {
  const title = el("input", { maxlength: "120", required: "required" });
  const desc = el("textarea", { maxlength: "4000" });
  const queue = el("select", {}, ...["HARDWARE", "SOFTWARE", "NETWORK", "ACCESS"].map((q) => el("option", { value: q }, q)));
  const prio = el("select", {}, ...["LOW", "MEDIUM", "HIGH", "URGENT"].map((p) => el("option", { value: p }, p)));
  const card = el("div", { class: "card" }, el("h2", {}, "New ticket"),
    el("label", {}, "Title (5 to 120 characters)"), title,
    el("label", {}, "Description"), desc,
    el("div", { class: "grid2" }, el("div", {}, el("label", {}, "Queue"), queue), el("div", {}, el("label", {}, "Priority"), prio)),
    el("p", { class: "muted" }, "Please do not paste card numbers or passwords. Tickets that contain a card number are rejected."));
  const btn = el("button", {}, "Submit ticket");
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      await api("/tickets", "POST", { title: title.value.trim(), description: desc.value.trim(), queue: queue.value, priority: prio.value });
      title.value = ""; desc.value = "";
      flash(card, "Ticket created.", true);
      onCreated();
    } catch (e) { flash(card, e.message, false); }
    btn.disabled = false;
  });
  card.append(el("p", {}, btn));
  return card;
}

async function viewTicket(id) {
  show(el("div", { class: "card" }, "Loading..."));
  let t;
  try { t = await api("/tickets/" + encodeURIComponent(id)); }
  catch (e) { show(el("div", { class: "card" }, el("p", { class: "msg err" }, e.message), el("button", { class: "secondary", onclick: viewList }, "Back"))); return; }

  const head = el("div", { class: "card" },
    el("div", { class: "row between" }, el("h2", {}, t.title), el("button", { class: "secondary small", onclick: viewList }, "Back to list")),
    el("p", { class: "row" }, badge(t.status), badge(t.priority), el("span", { class: "muted" }, "Queue " + t.queue + " | created " + when(t.createdAt))),
    el("p", { class: "desc" }, t.description));

  const next = STATUS_NEXT[t.status] || [];
  if (next.length) {
    head.append(el("div", { class: "row" }, el("span", { class: "muted" }, "Change status:"),
      ...next.map((s) => el("button", { class: "small", onclick: async () => {
        try { await api("/tickets/" + id, "PATCH", { status: s }); viewTicket(id); }
        catch (e) { flash(head, e.message, false); }
      } }, "Move to " + s))));
  }

  const comments = el("div", { class: "card" }, el("h2", {}, "Comments"),
    ...(t.comments || []).map((c) => el("div", { class: "comment" }, el("div", { class: "muted" }, when(c.createdAt)), c.body)));
  if (!(t.comments || []).length) comments.append(el("p", { class: "muted" }, "No comments yet."));
  const cbox = el("textarea", { maxlength: "2000" });
  const cbtn = el("button", {}, "Add comment");
  cbtn.addEventListener("click", async () => {
    cbtn.disabled = true;
    try { await api("/tickets/" + id + "/comments", "POST", { body: cbox.value.trim() }); viewTicket(id); }
    catch (e) { flash(comments, e.message, false); cbtn.disabled = false; }
  });
  comments.append(el("label", {}, "New comment"), cbox, el("p", {}, cbtn));

  const files = el("div", { class: "card" }, el("h2", {}, "Attachments"));
  for (const f of t.attachments || []) {
    files.append(el("div", { class: "row between" }, el("span", {}, f.fileName + " (" + Math.ceil(f.size / 1024) + " KB)"),
      el("button", { class: "secondary small", onclick: async () => {
        try { const d = await api("/tickets/" + id + "/attachments/" + f.fileId); window.open(d.url, "_blank", "noopener"); }
        catch (e) { flash(files, e.message, false); }
      } }, "Download")));
  }
  if (!(t.attachments || []).length) files.append(el("p", { class: "muted" }, "No files."));
  if (me.role !== "Admins") {
    const pick = el("input", { type: "file", accept: ".png,.jpg,.jpeg,.pdf,.txt,.log" });
    const ubtn = el("button", {}, "Upload");
    ubtn.addEventListener("click", async () => {
      const file = pick.files[0];
      if (!file) return flash(files, "Choose a file first.", false);
      const ext = file.name.split(".").pop().toLowerCase();
      if (!FILE_TYPES[ext]) return flash(files, "Allowed types: png, jpg, pdf, txt, log (not .har).", false);
      ubtn.disabled = true;
      try {
        const d = await api("/tickets/" + id + "/attachments", "POST", { fileName: file.name, contentType: FILE_TYPES[ext], size: file.size });
        const form = new FormData();
        for (const [k, v] of Object.entries(d.upload.fields)) form.append(k, v);
        form.append("file", file);                       // the file field must come last
        const up = await fetch(d.upload.url, { method: "POST", body: form });
        if (!up.ok) throw new Error("Upload was refused (" + up.status + ").");
        flash(files, "Uploaded. The file is scanned for malware before it can be downloaded.", true);
        setTimeout(() => viewTicket(id), 1200);
      } catch (e) { flash(files, e.message, false); ubtn.disabled = false; }
    });
    files.append(el("label", {}, "Add a file (up to 10 MB, 5 per ticket)"), pick, el("p", {}, ubtn));
  }
  show(head, comments, files);
}

/* ---------- start ---------- */
async function start() {
  const q = new URLSearchParams(location.search);
  try {
    if (q.get("code")) {
      await finishLogin(q.get("code"), q.get("state"));
      history.replaceState(null, "", REDIRECT);
    } else if (q.get("error")) {
      history.replaceState(null, "", REDIRECT);
      return viewLogin("Sign-in was cancelled or refused.");
    }
  } catch (e) { history.replaceState(null, "", REDIRECT); return viewLogin(e.message); }

  const token = sessionStorage.getItem("idToken");
  me = token ? readUser(token) : null;
  if (!me) { who.replaceChildren(); return viewLogin(); }
  who.replaceChildren(el("span", {}, me.email), badge(me.role + (me.queue ? " / " + me.queue : "")), el("button", { class: "secondary small", onclick: logout }, "Sign out"));
  if (me.role === "none") return show(el("div", { class: "card" }, el("p", { class: "msg err" }, "Your account has no role yet. Ask an administrator.")));
  viewList();
}
start();
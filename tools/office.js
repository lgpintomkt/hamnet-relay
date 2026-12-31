"use strict";
const $ = id => document.getElementById(id);
const token = location.hash.slice(1) || sessionStorage.getItem("console");
if (location.hash) {
  sessionStorage.setItem("console", token);
  history.replaceState(null, "", "/");
}
let data, active, issued, filter = "all", busy = false;
const time = t => t ? new Date(t * 1000).toLocaleString() : "Permanent";
const state = r => r.code ? "Approval" : r.deadline ? "Awaiting reply" : r.enrolled ? "Enrolled" : "Approved";
const badge = r => r.code || r.deadline ? "wait" : r.enrolled ? "good" : "";
function message(text, error = false) {
  $("message").textContent = text;
  $("message").hidden = !text;
  $("message").className = error ? "error" : "good";
}
async function api(action, extra = {}) {
  const response = await fetch("/api", {
    method:"POST", headers:{"Content-Type":"application/json", Authorization:"Bearer " + token},
    body:JSON.stringify({action, ...extra})
  });
  const result = await response.json();
  if (!response.ok || result.error) throw Error(result.error || "Check the local console.");
  return result;
}
async function task(fn) {
  if (busy) return;
  busy = true;
  document.querySelectorAll("button,input").forEach(el => el.disabled = true);
  message("Working…");
  try { await fn(); }
  catch (e) { message(e.message, true); }
  finally {
    busy = false;
    document.querySelectorAll("button,input").forEach(el => el.disabled = false);
  }
}
function list() {
  const query = $("search").value.trim().toLowerCase();
  const rows = data.rows.filter(r => (filter === "all" || r[filter]) &&
    [r.call.toLowerCase(), r.ref, r.code || ""].some(v => v.includes(query)));
  document.querySelectorAll("nav button").forEach(b => b.classList.toggle("selected", b.dataset.filter === filter));
  $("list").replaceChildren();
  for (const r of rows) {
    const button = document.createElement("button");
    button.className = "row" + (active === r ? " selected" : "");
    const tag = document.createElement("small"), ref = document.createElement("span");
    tag.className = badge(r);
    tag.textContent = state(r);
    ref.textContent = r.code ? "Request " + r.code : r.ref;
    button.append(tag, r.call, ref);
    button.onclick = () => { if (!busy) { message(""); select(r); } };
    $("list").append(button);
  }
  if (!rows.length) $("list").textContent = "No matching browsers";
  return rows;
}
function select(r) {
  if (active?.ref !== r?.ref || active?.deadline !== r?.deadline) {
    $("file").value = $("fingerprint").value = "";
  }
  active = r;
  list();
  $("empty").hidden = !!r;
  $("detail").hidden = !r;
  if (!r) return;
  $("call").textContent = r.call;
  $("ref").textContent = "Browser · " + r.ref;
  $("status").textContent = state(r);
  $("status").className = badge(r);
  $("expiry").textContent = (r.code ? "Request expiry · " : "Browser expiry · ") + time(r.expires);
  $("request").hidden = !r.code;
  $("approve").textContent = "Approve · " + data.duration;
  $("code").textContent = r.code || "";
  $("disabled").hidden = !!r.code || data.enabled;
  $("workflow").hidden = !!r.code || !data.enabled;
  $("remove").hidden = !(r.enrolled || r.deadline);
  $("remove").textContent = r.enrolled ? "Remove automatic login" : "Cancel pending enrollment";
  $("issue").textContent = r.deadline ? "Replace pending file" : "Generate & download HTML";
  $("issued").hidden = !(issued && issued.ref === r.ref && issued.deadline === r.deadline);
  $("hash").textContent = $("issued").hidden ? "" : issued.sha;
  $("deadline").textContent = r.deadline ? "Reply due by " + time(r.deadline) +
    (r.enrolled ? ". Existing login remains active until import." : "") :
    r.enrolled ? "Automatic login is ready. Use the next authenticator code." : "Generate the offline file first.";
  $("upload").hidden = !r.deadline;
}
async function load(ref, note = "") {
  data = await api("list");
  $("station").textContent = data.station;
  const rows = list();
  select(rows.find(r => r.ref === ref) || rows[0]);
  message(note);
}
function download() {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([Uint8Array.from(atob(issued.html), c => c.charCodeAt(0))],
    {type:"application/octet-stream"}));
  link.download = "WebDV-" + issued.ref + ".html";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
}
function identity() { return {ref:active.ref, call:active.call}; }
$("refresh").onclick = () => task(() => load(active?.ref));
$("search").oninput = () => { if (data) select(list()[0]); };
document.querySelectorAll("nav button").forEach(b => b.onclick = () => {
  if (data) { filter = b.dataset.filter; select(list()[0]); }
});
for (const action of ["approve","reject","remove"]) {
  $(action).onclick = () => task(async () => {
    const detail = action === "remove" ? "Delete the saved login and pending enrollment for this browser? Browser approval remains." :
      action === "approve" ? "Approve this verified request for " + data.duration + "?" : "Reject this request?";
    if (!confirm(active.call + " · " + (active.code || active.ref) + "\n" + detail)) return message("");
    await api(action, {...identity(), code:active.code});
    if (action === "remove") issued = null;
    filter = "all";
    $("search").value = "";
    await load(active.ref, active.call + " · " + ({approve:"Browser approved",reject:"Request rejected",remove:"Enrollment removed"})[action]);
  });
}
$("issue").onclick = () => task(async () => {
  if (active.deadline && !confirm("Replace the pending file for " + active.call + "? The previous reply will no longer work.")) return message("");
  const ref = active.ref;
  const result = await api("issue", identity());
  issued = {...result, ref, deadline:result.deadline};
  download();
  await load(ref, "HTML generated for " + active.call + ". Send the file and verify its SHA-256 separately.");
});
$("download").onclick = download;
$("copy").onclick = async () => {
  try { await navigator.clipboard.writeText(issued.sha); message("SHA-256 copied."); }
  catch { message("Select the SHA-256 below and copy it manually.", true); }
};
$("import").onclick = () => task(async () => {
  const file = $("file").files[0];
  const fingerprint = $("fingerprint").value.trim();
  if (!file || !/\.webdv$/i.test(file.name) || !file.size || file.size > 8192)
    throw Error("Select the encrypted .webdv reply (up to 8 KB).");
  if (!/^[a-f0-9]{32}$/i.test(fingerprint))
    throw Error("Enter the operator’s 32-character fingerprint. The browser reference is only 16 characters.");
  const reply = btoa(String.fromCharCode(...new Uint8Array(await file.arrayBuffer())));
  await api("import", {...identity(), reply, fingerprint});
  issued = null;
  filter = "all";
  $("file").value = $("fingerprint").value = "";
  await load(active.ref, active.call + " enrolled. Ask them to refresh their approved browser and use the next authenticator code.");
});
task(() => load());

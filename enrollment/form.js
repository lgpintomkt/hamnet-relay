"use strict";
const cfg = JSON.parse(atob("CONFIG64"));
const $ = id => document.getElementById(id);
const bytes = s => new TextEncoder().encode(s);
const url64 = a => btoa(String.fromCharCode(...new Uint8Array(a)))
  .replaceAll("+","-").replaceAll("/","_").replaceAll("=","");
function base32(raw) {
  // 20 bytes is exactly 32 base32 digits.
  const bits = Array.from(raw, b => b.toString(2).padStart(8,"0")).join("");
  return bits.match(/.{5}/g).map(s => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"[parseInt(s,2)]).join("");
}
async function totp(secret, time) {
  const block = new ArrayBuffer(8);
  new DataView(block).setBigUint64(0, BigInt(Math.floor(time / 30000)));
  const key = await crypto.subtle.importKey("raw",secret,{name:"HMAC",hash:"SHA-1"},false,["sign"]);
  const mac = new DataView(await crypto.subtle.sign("HMAC",key,block));
  return String((mac.getUint32(mac.getUint8(19)&15) & 0x7fffffff) % 1000000).padStart(6,"0");
}
async function encryptRecord(data) {
  const publicKey = await crypto.subtle.importKey("spki",Uint8Array.from(atob(cfg.public),c=>c.charCodeAt(0)),
    {name:"RSA-OAEP",hash:"SHA-256"},false,["encrypt"]);
  const raw = crypto.getRandomValues(new Uint8Array(32));
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const wrapped = await crypto.subtle.encrypt({name:"RSA-OAEP"},publicKey,raw);
  const key = await crypto.subtle.importKey("raw",raw,"AES-GCM",false,["encrypt"]);
  raw.fill(0);
  const header = url64(bytes(JSON.stringify({alg:"RSA-OAEP-256",enc:"A256GCM"})));
  const sealed = new Uint8Array(await crypto.subtle.encrypt({name:"AES-GCM",iv,additionalData:bytes(header)},
    key,bytes(JSON.stringify(data))));
  return [header,url64(wrapped),url64(iv),url64(sealed.slice(0,-16)),url64(sealed.slice(-16))].join(".");
}
function init() {
  if (cfg.contact) $("recipient").textContent=cfg.contact;
  const expires = new Date(cfg.expires*1000);
  $("who").textContent = [cfg.station,cfg.call,cfg.tag,"Expires "+expires.toLocaleString()].join(" · ");
  if (location.protocol !== "file:" || !globalThis.crypto?.subtle)
    return $("msg").textContent = "Save this file first and open it locally in a current desktop browser.";
  if (Date.now() >= expires) return $("msg").textContent = "Expired. Ask for a new file.";
  const secret = crypto.getRandomValues(new Uint8Array(20));
  const seed = base32(secret);
  const label = encodeURIComponent(cfg.call+" "+cfg.tag.slice(0,6));
  const uri = "otpauth://totp/WebDV:"+label+"?secret="+seed+"&issuer=WebDV&digits=6&period=30&algorithm=SHA1";
  new QRCode($("qr"),{text:uri,width:220,height:220,correctLevel:QRCode.CorrectLevel.M});
  $("qr").removeAttribute("title");
  $("seed").textContent = seed;
  $("entry").hidden=false;
  $("msg").textContent="";
  $("make").onclick=async()=>{
    $("make").disabled=true;
    const fail = text => { $("msg").textContent=text; $("make").disabled=false; };
    try {
      if (Date.now() >= expires) return fail("Expired. Ask for a new file.");
      const email=$("email").value.trim(), password=$("password").value;
      if (!email || !$("email").checkValidity() || ![email,password].every(
        s=>/^[ -~]{1,128}$/.test(s) && s.split("%s").length<=8))
        return fail("Check email and password. Android entry supports 1–128 printable ASCII characters.");
      if (password!==$("repeat").value) return fail("Passwords do not match.");
      if (await totp(secret,Date.now())!==$("code").value) return fail("Check the clock and enter a fresh code.");
      const text=await encryptRecord({tag:cfg.tag,call:cfg.call,email,password,seed});
      const hash=await crypto.subtle.digest("SHA-256",bytes(text));
      $("print").textContent=Array.from(new Uint8Array(hash).slice(0,16),n=>n.toString(16).padStart(2,"0")).join("");
      $("download").href=URL.createObjectURL(new Blob([text],{type:"application/octet-stream"}));
      $("download").download=cfg.tag+".webdv";
      secret.fill(0);
      $("entry").remove();
      $("msg").textContent="";
      $("done").hidden=false;
    } catch { fail("Encryption failed. Do not send anything. Check your desktop browser."); }
  };
}
init();

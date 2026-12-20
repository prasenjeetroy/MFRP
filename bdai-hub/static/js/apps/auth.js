/**
 * apps/auth.js -- Login & registration screen.
 *
 * Front-end validation (password strength meter, required fields) is for
 * USER EXPERIENCE only.  The server re-validates everything, because anyone
 * can bypass a browser and send requests directly (try it with curl!).
 */

import { api } from "../core/api.js";
import { h, mount as fill, toast, busy } from "../core/dom.js";
import { icon } from "../core/icons.js";

function strength(pw) {
  let s = 0;
  if (pw.length >= 8) s++;
  if (pw.length >= 12) s++;
  if (/[A-Za-z]/.test(pw) && /\d/.test(pw)) s++;
  if (/[^A-Za-z0-9]/.test(pw) || (/[a-z]/.test(pw) && /[A-Z]/.test(pw))) s++;
  return pw ? Math.max(1, s) : 0;
}

export async function mount(root, ctx) {
  document.body.classList.remove("in-app");
  root.className = "";
  let mode = "login";
  // What this server allows: open/closed sign-ups and which access keys are needed.
  let config = { registration_open: true, user_key_required: false, admin_key_required: false,
                 first_account_admin: false, demo: false };
  try { config = { ...config, ...(await api.get("/api/auth/config")) }; } catch { /* keep defaults */ }
  const formHost = h("div");

  const features = [
    ["flask", "ML from scratch", "10 algorithms in readable Python"],
    ["code", "Your own language", "BDAI Script: lexer → parser → interpreter"],
    ["shield", "Real login security", "PBKDF2 hashing, sessions, rate limits"],
    ["book", "12-lesson academy", "Functions, HTTP, full-stack, neural nets"],
  ];

  function render() {
    const errors = h("div");
    const username = h("input", { class: "input", name: "username", autocomplete: "username", required: true, placeholder: "e.g. ada_lovelace" });
    const display = h("input", { class: "input", name: "display_name", placeholder: "How should we greet you?" });
    const password = h("input", {
      class: "input", type: "password", name: "password", required: true,
      autocomplete: mode === "login" ? "current-password" : "new-password",
    });
    const keyNeeded = mode === "login" ? config.user_key_required || config.admin_key_required
                                       : config.user_key_required;
    const accessKey = h("input", { class: "input", type: "password", name: "access_key", id: "k",
                                   autocomplete: "off", spellcheck: false });
    const keyHelp = mode === "register" || config.user_key_required
      ? "Required on this server. Ask the owner for it."
      : "Only needed for admin accounts.";
    const meter = h("div", { class: "pw-meter" }, h("i"), h("i"), h("i"), h("i"));
    const meterText = h("div", { class: "help" }, "8+ characters with letters and digits");
    password.addEventListener("input", () => {
      const s = strength(password.value);
      meter.className = `pw-meter s${s}`;
      meterText.textContent = ["8+ characters with letters and digits", "Weak", "Okay", "Good", "Strong"][s];
    });
    const show = h("button", { type: "button", class: "btn ghost sm", onClick: () => {
      password.type = password.type === "password" ? "text" : "password";
      show.textContent = password.type === "password" ? "Show" : "Hide";
    } }, "Show");
    const submit = h("button", { class: "btn primary block", type: "submit" }, mode === "login" ? "Log in" : "Create account");

    const form = h("form", {
      novalidate: true,
      onSubmit: (e) => {
        e.preventDefault();
        fill(errors);
        busy(submit, async () => {
          try {
            const body = { username: username.value.trim(), password: password.value };
            if (mode === "register") body.display_name = display.value.trim();
            if (keyNeeded) body.access_key = accessKey.value.trim();
            const { user } = await api.post(mode === "login" ? "/api/auth/login" : "/api/auth/register", body);
            ctx.setUser(user);
            toast(mode === "login" ? `Welcome back, ${user.display_name}!` : `Account created. Welcome, ${user.display_name}!`, "success");
            ctx.go("/");
          } catch (err) {
            fill(errors, h("div", { class: "callout bad", style: { marginBottom: "14px" } }, icon("alert"), h("div", {}, err.message)));
            const f = err.details?.field;
            if (f === "username") username.classList.add("invalid");
            if (f === "password") password.classList.add("invalid");
            if (f === "access_key") accessKey.classList.add("invalid");
          }
        });
      },
    },
      errors,
      h("div", { class: "field" }, h("label", { for: "u" }, "Username"), Object.assign(username, { id: "u" })),
      mode === "register" ? h("div", { class: "field" }, h("label", {}, "Display name ", h("span", { class: "faint" }, "(optional)")), display) : null,
      h("div", { class: "field" },
        h("label", { for: "p" }, "Password", show),
        Object.assign(password, { id: "p" }),
        mode === "register" ? [meter, meterText] : null),
      keyNeeded ? h("div", { class: "field" }, h("label", { for: "k" }, "Access key"), accessKey,
        h("div", { class: "help" }, keyHelp)) : null,
      submit);
    [username, password, accessKey].forEach((el) => el.addEventListener("input", () => el.classList.remove("invalid")));

    fill(formHost, h("div", { class: "card glow auth-card" },
      h("h2", {}, mode === "login" ? "Log in" : "Create your account"),
      h("p", { class: "muted small" }, mode === "login"
        ? "Your session is stored in a secure HttpOnly cookie."
        : config.first_account_admin ? "The first account on a new server becomes the admin."
          : "New accounts are normal users."),
      form,
      config.registration_open
        ? h("div", { class: "auth-switch" },
            mode === "login" ? "New here? " : "Already have an account? ",
            h("button", { type: "button", onClick: () => { mode = mode === "login" ? "register" : "login"; render(); } },
              mode === "login" ? "Create an account" : "Log in"))
        : h("div", { class: "auth-switch" }, "Sign-ups are closed. Ask the owner for an account."),
      config.demo
        ? h("div", { class: "demo-hint" }, "Demo account: ", h("code", { class: "inline" }, "demo"), " / ", h("code", { class: "inline" }, "demo12345"))
        : null));
    username.focus();
  }

  fill(root, h("div", { class: "auth-page" },
    h("div", { class: "auth-hero" },
      h("div", { class: "badge accent", style: { marginBottom: "18px" } }, icon("sparkle"), "Big Data · AI · DSL"),
      h("h1", {}, "Learn ", h("span", { class: "grad" }, "machine learning"), h("br"), "by building the machine."),
      h("p", { class: "lead" }, "BDAI Hub is a full-stack learning server: Python backend, HTML/CSS/JS frontend, a home-made programming language and thirteen apps — all open for you to read and modify."),
      h("div", { class: "auth-features" }, features.map(([ic, title, text]) =>
        h("div", { class: "auth-feature" }, icon(ic), h("div", {}, h("b", {}, title), text))))),
    formHost));
  render();
}

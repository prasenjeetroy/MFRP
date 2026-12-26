/**
 * apps/profile.js -- Account & Security: profile, password, sessions,
 * activity log, and (for admins) user management.
 */

import { api } from "../core/api.js";
import { h, mount as fill, fmt, toast, busy, field, table, modal } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { logout } from "../main.js";

// Ask for the person's own password, then run action({ password }).  If they
// forgot it and the server has an access key, action({ access_key }) instead.
// A wrong answer keeps the dialog open with the server's message.
let keyFallback = null;      // { user, admin }: may the access key stand in for a password?
async function canUseKey(role) {
  if (!keyFallback) {
    try { keyFallback = (await api.get("/api/auth/config")).confirm_with_key || {}; } catch { keyFallback = {}; }
  }
  return Boolean(keyFallback[role === "admin" ? "admin" : "user"]);
}

async function passwordDialog(title, message, okLabel, action, danger = false, role = "user") {
  const keyOk = await canUseKey(role);
  return modal((close) => {
    let useKey = false;
    const input = h("input", { type: "password", autocomplete: "current-password", placeholder: "Your password" });
    const label = h("label", {}, "Confirm with your password");
    const error = h("div", { class: "help", style: { color: "var(--danger, #f87171)", minHeight: "1.2em" } });
    const ok = h("button", { class: `btn ${danger ? "danger" : "primary"}`, type: "submit" }, okLabel);
    const swap = h("button", { class: "btn ghost sm", type: "button", onClick: () => {
      useKey = !useKey;
      label.textContent = useKey ? `Confirm with the ${role === "admin" ? "admin " : ""}access key` : "Confirm with your password";
      input.placeholder = useKey ? "Access key" : "Your password";
      input.autocomplete = useKey ? "off" : "current-password";
      swap.textContent = useKey ? "Use my password" : "Forgot your password? Use the access key";
      input.value = ""; error.textContent = ""; input.focus();
    } }, "Forgot your password? Use the access key");
    const submit = async (e) => {
      e.preventDefault();
      if (!input.value) { error.textContent = useKey ? "Type the access key to confirm." : "Type your password to confirm."; return; }
      ok.disabled = true;
      try {
        await action(useKey ? { access_key: input.value.trim() } : { password: input.value });
        close(true);
      } catch (err) {
        error.textContent = err.message;
        input.select();
      } finally {
        ok.disabled = false;
      }
    };
    return h("form", { onSubmit: submit },
      h("h2", {}, title),
      h("p", { class: "muted" }, message),
      h("div", { class: "field" }, label, input),
      keyOk ? swap : null,
      error,
      h("div", { class: "actions" },
        h("button", { class: "btn ghost", type: "button", onClick: () => close(false) }, "Cancel"), ok));
  });
}

function browserName(ua = "") {
  if (/Edg\//.test(ua)) return "Edge";
  if (/Chrome\//.test(ua)) return "Chrome";
  if (/Firefox\//.test(ua)) return "Firefox";
  if (/Safari\//.test(ua)) return "Safari";
  if (/curl|python|urllib/i.test(ua)) return "Script / CLI";
  return ua.slice(0, 30) || "Unknown";
}

export async function mount(root, ctx) {
  const user = ctx.user;
  const sessionsHost = h("div"), activityHost = h("div"), adminHost = h("div"), deleteHost = h("div");
  // Delete my account: anyone but the founder, after confirming with their password.
  api.get("/api/auth/me").then(({ user: me }) => {
    if (!me) return;
    fill(deleteHost, me.founder
      ? h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Delete account")),
          h("p", { class: "muted tiny" }, "You are the founder, so your account can't be deleted."))
      : h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Delete account")),
          h("p", { class: "muted tiny" }, "Deletes your account and everything in it: notes, tasks, scripts, models and activity. It can't be undone."),
          h("button", { class: "btn danger", onClick: async () => {
            const done = await passwordDialog("Delete your account?",
              "Everything in your account is deleted for good, and you are logged out.", "Delete my account",
              (cred) => api.post("/api/auth/delete-account", cred), true, me.role);
            if (done) { ctx.setUser(null); toast("Your account was deleted", "success"); location.hash = "#/login"; }
          } }, icon("trash"), "Delete my account")));
  }).catch(() => {});

  // ---------------------------------------------------------------- profile form
  const display = h("input", { class: "input", value: user.display_name });
  const saveProfile = h("button", { class: "btn", onClick: () => busy(saveProfile, async () => {
    try {
      const r = await api.put("/api/auth/profile", { display_name: display.value });
      ctx.setUser(r.user);
      toast("Profile updated", "success");
    } catch (err) { toast(err.message, "error"); }
  }) }, icon("save"), "Save");

  // ---------------------------------------------------------------- password form
  const cur = h("input", { class: "input", type: "password", autocomplete: "current-password" });
  const next = h("input", { class: "input", type: "password", autocomplete: "new-password" });
  const confirm = h("input", { class: "input", type: "password", autocomplete: "new-password" });
  const pwMsg = h("div");
  const pwBtn = h("button", { class: "btn primary", type: "submit" }, icon("lock"), "Change password");
  const pwForm = h("form", { onSubmit: (e) => {
    e.preventDefault();
    if (next.value !== confirm.value) return fill(pwMsg, h("div", { class: "callout bad" }, icon("alert"), "The new passwords don't match."));
    busy(pwBtn, async () => {
      try {
        await api.post("/api/auth/password", { current: cur.value, new: next.value });
        [cur, next, confirm].forEach((i) => { i.value = ""; });
        fill(pwMsg, h("div", { class: "callout good" }, icon("check"), "Password changed. All your other sessions were signed out."));
        loadSessions();
      } catch (err) { fill(pwMsg, h("div", { class: "callout bad" }, icon("alert"), err.message)); }
    });
  } }, pwMsg, field("Current password", cur), field("New password", next, "8+ characters with letters and digits"), field("Confirm new password", confirm), pwBtn);

  root.append(
    h("div", { class: "page-head" },
      h("div", {}, h("h1", {}, "Account & Security"), h("p", { class: "sub" }, "Everything the login system knows about you. Read lesson 4 to see how each piece is implemented.")),
      h("button", { class: "btn danger", onClick: logout }, icon("logout"), "Log out")),
    h("div", { class: "grid grid-2" },
      h("div", { class: "stack" },
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Profile")),
          h("div", { class: "row", style: { marginBottom: "16px" } },
            h("span", { class: "avatar", style: { width: "52px", height: "52px", fontSize: "1.3rem" } }, user.display_name.slice(0, 1).toUpperCase()),
            h("div", {}, h("div", { style: { fontWeight: 650 } }, `@${user.username}`),
              h("div", { class: "tiny muted" }, `${user.role} · joined ${fmt.date(user.created_at)}`))),
          field("Display name", h("div", { class: "input-group" }, display, saveProfile))),
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Change password")), pwForm),
        deleteHost),
      h("div", { class: "stack" },
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Active sessions"),
          h("button", { class: "btn sm", onClick: async () => { await api.post("/api/auth/logout-all"); toast("Other sessions signed out", "success"); loadSessions(); } }, "Sign out others")),
          sessionsHost),
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Activity log")), activityHost))),
    adminHost);

  async function loadSessions() {
    const { sessions } = await api.get("/api/auth/sessions");
    fill(sessionsHost, h("ul", { class: "timeline" }, sessions.map((s) => h("li", {},
      h("span", { class: "when" }, fmt.ago(s.created_at)),
      h("span", { class: "row between" },
        h("span", {}, browserName(s.user_agent), h("span", { class: "faint" }, ` · ${s.ip}`)),
        s.current ? h("span", { class: "badge good" }, "this device") : h("span", { class: "tiny faint" }, `expires ${fmt.date(s.expires_at)}`))))));
  }

  async function loadActivity() {
    const { activity } = await api.get("/api/system/activity?limit=30");
    fill(activityHost, h("ul", { class: "timeline", style: { maxHeight: "340px", overflow: "auto" } }, activity.map((a) => h("li", {},
      h("span", { class: "when" }, fmt.ago(a.created_at)),
      h("span", {}, h("span", { class: `badge ${a.kind === "security" ? "warn" : ""}`, style: { marginRight: "6px" } }, a.kind), a.detail)))));
  }

  async function loadAdmin() {
    if (user.role !== "admin") return;
    const { users, you_are_founder: founder } = await api.get("/api/admin/users");
    // Any admin can make a user an admin.  Only the founder can demote an admin
    // or delete an account, and nobody can demote or delete the founder.
    const act = (u, title, message, okLabel, run, done, danger) => async () => {
      if (await passwordDialog(title, message, okLabel, run, danger, "admin")) { toast(done, "success"); loadAdmin(); }
    };
    const actions = (u) => {
      const buttons = [];
      if (u.role !== "admin") {
        buttons.push(h("button", { class: "btn sm", onClick: act(u, `Make @${u.username} an admin?`,
          "Admins can see every account and make other users admins.", "Make admin",
          (cred) => api.put(`/api/admin/users/${u.id}/role`, { role: "admin", ...cred }), `@${u.username} is now an admin`) }, "Make admin"));
      } else if (founder && !u.founder) {
        buttons.push(h("button", { class: "btn sm", onClick: act(u, `Demote @${u.username}?`,
          "They become a normal user. You can make them an admin again later.", "Make user",
          (cred) => api.put(`/api/admin/users/${u.id}/role`, { role: "user", ...cred }), `@${u.username} is now a user`) }, "Make user"));
      }
      if (founder && u.id !== user.id) {
        buttons.push(h("button", { class: "btn sm danger", onClick: act(u, `Delete @${u.username}?`,
          "This deletes the account and everything in it (notes, tasks, scripts, models, activity). It can't be undone.", "Delete account",
          (cred) => api.post(`/api/admin/users/${u.id}/delete`, cred), `@${u.username} was deleted`, true) }, "Delete"));
      }
      return h("div", { style: { display: "flex", gap: "6px", justifyContent: "flex-end" } },
        u.id === user.id ? h("span", { class: "faint tiny" }, "you") : null, ...buttons);
    };
    fill(adminHost, h("section", { class: "card", style: { marginTop: "var(--gap)" } },
      h("div", { class: "card-head" }, h("h3", { class: "card-title-icon" }, icon("shield"), "Users (admin)"),
        h("span", { class: "hint" }, `${users.length} accounts${founder ? " · you are the founder" : ""}`)),
      table(["user", "display name", "role", "joined", "last login", "sessions", "models", ""], users.map((u) => [
        `@${u.username}`, u.display_name,
        u.founder ? h("span", { class: "badge violet" }, "founder") : u.role === "admin" ? h("span", { class: "badge accent" }, "admin") : "user",
        fmt.date(u.created_at), u.last_login ? fmt.ago(u.last_login) : "never", u.sessions, u.models, actions(u),
      ]), { numeric: [5, 6] })));
  }

  await Promise.all([loadSessions(), loadActivity(), loadAdmin()]);
}

/**
 * apps/profile.js -- Account & Security: profile, password, sessions,
 * activity log, and (for admins) user management.
 */

import { api } from "../core/api.js";
import { h, mount as fill, fmt, toast, busy, field, table } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { logout } from "../main.js";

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
  const sessionsHost = h("div"), activityHost = h("div"), adminHost = h("div");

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
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Change password")), pwForm)),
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
    const { users } = await api.get("/api/admin/users");
    fill(adminHost, h("section", { class: "card", style: { marginTop: "var(--gap)" } },
      h("div", { class: "card-head" }, h("h3", { class: "card-title-icon" }, icon("shield"), "Users (admin)"), h("span", { class: "hint" }, `${users.length} accounts`)),
      table(["user", "display name", "role", "joined", "last login", "sessions", "models", ""], users.map((u) => [
        `@${u.username}`, u.display_name, u.role, fmt.date(u.created_at), u.last_login ? fmt.ago(u.last_login) : "never", u.sessions, u.models,
        u.id === user.id ? h("span", { class: "faint tiny" }, "you") : h("button", { class: "btn sm", onClick: async () => {
          try {
            await api.put(`/api/admin/users/${u.id}/role`, { role: u.role === "admin" ? "user" : "admin" });
            toast("Role updated", "success");
            loadAdmin();
          } catch (err) { toast(err.message, "error"); }
        } }, u.role === "admin" ? "Make user" : "Make admin"),
      ]), { numeric: [5, 6] })));
  }

  await Promise.all([loadSessions(), loadActivity(), loadAdmin()]);
}

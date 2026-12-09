/*
 * AI chat widget. One script tag on the customer's website:
 *   <script src="https://YOUR-SERVER/widget.js" data-agent="agt_..." async></script>
 *
 * No dependencies. Everything lives in a shadow root, so the page's CSS cannot break the widget and the widget's CSS
 * cannot break the page. Visitor text and AI answers are only ever inserted as text (never as HTML).
 */
(function () {
  "use strict";
  if (window.__aiWidgetLoaded) return;
  window.__aiWidgetLoaded = true;

  var script = document.currentScript || document.querySelector("script[data-agent]");
  if (!script) return;
  var KEY = script.getAttribute("data-agent");
  if (!KEY) return;
  var API = (script.getAttribute("data-api") || new URL(script.src, location.href).origin).replace(/\/$/, "");
  var BASE = API + "/api/v1/public/agents/" + encodeURIComponent(KEY);

  // ---- small helpers -------------------------------------------------------------------------------------------
  function store(action, name, value) {
    try {  // storage can be blocked (private mode, strict cookies): the widget still works, it just forgets
      if (action === "get") return window.localStorage.getItem(name);
      if (action === "set") window.localStorage.setItem(name, value);
      if (action === "del") window.localStorage.removeItem(name);
    } catch (e) { /* ignore */ }
    return null;
  }

  function randomId() {
    var bytes = new Uint8Array(16);
    (window.crypto || window.msCrypto).getRandomValues(bytes);
    return Array.prototype.map.call(bytes, function (b) { return ("0" + b.toString(16)).slice(-2); }).join("");
  }

  var visitorId = store("get", "aiw_visitor");
  if (!visitorId || !/^[A-Za-z0-9_-]{16,64}$/.test(visitorId)) {
    visitorId = randomId();
    store("set", "aiw_visitor", visitorId);
  }
  var CONV_KEY = "aiw_conv_" + KEY;

  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === "class") node.className = attrs[k];
      else if (k === "text") node.textContent = attrs[k];
      else node.setAttribute(k, attrs[k]);
    });
    (children || []).forEach(function (c) { if (c) node.appendChild(c); });
    return node;
  }

  function safeUrl(value) {
    try {
      var u = new URL(value, location.href);
      return u.protocol === "http:" || u.protocol === "https:" ? u.href : "";
    } catch (e) { return ""; }
  }

  function api(method, path, body) {
    return fetch(BASE + path, {
      method: method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
      credentials: "omit"
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (!res.ok) { var err = new Error(data.detail || "Request failed"); err.status = res.status; err.data = data; throw err; }
        return data;
      });
    });
  }

  // ---- styles --------------------------------------------------------------------------------------------------
  var SIZES = { small: 320, medium: 380, large: 440 };
  function css(color, side) {
    return [
      ":host{all:initial}",
      "*{box-sizing:border-box}",
      ".w{--c:" + color + ";--bg:#fff;--fg:#0f172a;--muted:#64748b;--line:#e2e8f0;--bot:#f1f5f9;--shadow:0 20px 50px -12px rgba(15,23,42,.22);",
      "font-family:'Inter',system-ui,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;font-size:14px;line-height:1.5;color:var(--fg);-webkit-font-smoothing:antialiased}",
      ".w.dark{--bg:#0f172a;--fg:#f8fafc;--muted:#94a3b8;--line:#334155;--bot:#1e293b;--shadow:0 20px 50px -12px rgba(0,0,0,.6)}",
      ".launcher{position:fixed;bottom:20px;" + side + ":20px;width:58px;height:58px;border-radius:50%;border:0;background:var(--c);color:#fff;cursor:pointer;",
      "box-shadow:0 10px 25px -5px rgba(99,102,241,.45),0 4px 10px -2px rgba(15,23,42,.15);display:flex;align-items:center;justify-content:center;z-index:2147483646;transition:transform .16s ease,box-shadow .16s ease}",
      ".launcher:hover{transform:translateY(-2px) scale(1.04);box-shadow:0 14px 30px -5px rgba(99,102,241,.55)}.launcher:focus-visible,button:focus-visible,textarea:focus-visible,a:focus-visible{outline:3px solid var(--c);outline-offset:2px}",
      ".panel{position:fixed;bottom:90px;" + side + ":20px;width:var(--w);max-width:calc(100vw - 24px);height:min(620px,calc(100vh - 110px));background:var(--bg);",
      "border-radius:16px;box-shadow:var(--shadow);display:none;flex-direction:column;overflow:hidden;z-index:2147483647;border:1px solid var(--line);animation:pop .18s cubic-bezier(.16,1,.3,1)}",
      "@keyframes pop{from{opacity:0;transform:translateY(8px) scale(.98)}to{opacity:1;transform:none}}",
      ".panel.open{display:flex}",
      "@media (max-width:480px){.panel{inset:0;width:100%;max-width:none;height:100%;border-radius:0;bottom:0;border:0}.launcher.hidden-mobile{display:none}}",
      ".head{display:flex;align-items:center;gap:12px;padding:14px 16px;background:var(--c);color:#fff}",
      ".avatar{width:38px;height:38px;border-radius:50%;background:rgba(255,255,255,.2);display:flex;align-items:center;justify-content:center;font-weight:700;overflow:hidden;flex:none}",
      ".avatar img{width:100%;height:100%;object-fit:cover}",
      ".title{flex:1;min-width:0}.title b{display:block;font-size:15px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.title small{display:inline-flex;align-items:center;gap:5px;font-size:12px;opacity:.92}.title small::before{content:'';width:7px;height:7px;border-radius:50%;background:#4ade80;display:inline-block}",
      ".close{background:none;border:0;color:#fff;cursor:pointer;font-size:22px;line-height:1;padding:6px;border-radius:8px;transition:background .15s}.close:hover{background:rgba(255,255,255,.18)}",
      ".endbtn{background:rgba(255,255,255,.18);border:0;color:#fff;cursor:pointer;font:inherit;font-size:12px;font-weight:500;padding:5px 10px;border-radius:999px;transition:background .15s}",
      ".endbtn:hover{background:rgba(255,255,255,.3)}.endbtn[hidden]{display:none}",
      ".rate,.lf{align-self:stretch;gap:8px}.rate b,.lf b{font-weight:600}",
      ".lf label{display:flex;flex-direction:column;gap:3px;font-size:13px;color:var(--muted)}",
      ".lf input,.lf textarea{border:1px solid var(--line);border-radius:10px;padding:8px 10px;font:inherit;font-size:14px;background:var(--bg);color:var(--fg);min-height:38px}",
      ".lf .e{color:#b91c1c;font-size:12px;min-height:0}.w.dark .lf .e{color:#fca5a5}",
      ".lf .row{display:flex;gap:8px;align-items:center}.lf .go{background:var(--c);color:#fff;border:0;border-radius:10px;padding:8px 14px;cursor:pointer;font:inherit}",
      ".lf .go:disabled{opacity:.5;cursor:not-allowed}.lf .skip{background:none;border:0;color:var(--muted);cursor:pointer;font:inherit;text-decoration:underline}",
      ".stars{display:flex;gap:4px}.star{background:none;border:0;cursor:pointer;font-size:28px;line-height:1;color:var(--line);padding:2px}",
      ".star.on{color:#f59e0b}.rate textarea{min-height:56px;font-size:14px}",
      ".rate .row{display:flex;gap:8px;align-items:center}.rate .go{background:var(--c);color:#fff;border:0;border-radius:10px;padding:8px 14px;cursor:pointer;font:inherit}",
      ".rate .go:disabled{opacity:.5;cursor:not-allowed}.rate .skip{background:none;border:0;color:var(--muted);cursor:pointer;font:inherit;text-decoration:underline}",
      ".log{flex:1;overflow-y:auto;padding:14px;display:flex;flex-direction:column;gap:10px;scroll-behavior:smooth}",
      ".msg{max-width:84%;padding:9px 12px;border-radius:14px;white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word}",
      ".msg.bot{background:var(--bot);align-self:flex-start;border-bottom-left-radius:4px}",
      ".msg.user{background:var(--c);color:#fff;align-self:flex-end;border-bottom-right-radius:4px}",
      ".msg.err{background:transparent;color:#b91c1c;align-self:center;font-size:13px;text-align:center;max-width:95%}",
      ".w.dark .msg.err{color:#fca5a5}",
      ".msg a{color:inherit;text-decoration:underline}",
      ".typing{display:flex;gap:4px;padding:12px 14px}.typing i{width:7px;height:7px;border-radius:50%;background:var(--muted);animation:b 1.2s infinite}",
      ".typing i:nth-child(2){animation-delay:.2s}.typing i:nth-child(3){animation-delay:.4s}",
      "@keyframes b{0%,60%,100%{opacity:.3;transform:none}30%{opacity:1;transform:translateY(-3px)}}",
      "@media (prefers-reduced-motion:reduce){.typing i{animation:none;opacity:.6}.log{scroll-behavior:auto}.launcher{transition:none}}",
      ".chips{display:flex;flex-wrap:wrap;gap:6px;padding:0 14px 12px}",
      ".chip{border:1px solid var(--line);color:var(--fg);background:var(--bg);border-radius:999px;padding:7px 13px;cursor:pointer;font:inherit;font-size:13px;font-weight:500;box-shadow:0 1px 2px rgba(15,23,42,.05);transition:border-color .15s,background .15s,color .15s}",
      ".chip:hover{border-color:var(--c);color:var(--c);background:rgba(99,102,241,.06)}",
      ".card{align-self:flex-start;border:1px solid var(--line);border-radius:12px;padding:12px 14px;font-size:14px;display:flex;flex-direction:column;gap:4px;background:var(--bg)}",
      ".card a{color:var(--c);font-weight:600}",
      ".form{display:flex;gap:8px;padding:12px 14px;border-top:1px solid var(--line);align-items:flex-end;background:var(--bg)}",
      "textarea{flex:1;resize:none;border:1px solid var(--line);border-radius:12px;padding:9px 12px;font:inherit;background:var(--bg);color:var(--fg);max-height:120px;min-height:40px;transition:border-color .15s}",
      "textarea:focus{border-color:var(--c)}",
      ".send{border:0;background:var(--c);color:#fff;border-radius:10px;width:40px;height:40px;cursor:pointer;display:flex;align-items:center;justify-content:center;flex:none;transition:opacity .15s}",
      ".send:disabled{opacity:.45;cursor:not-allowed}",
      ".brand{text-align:center;font-size:11px;color:var(--muted);padding:0 0 10px}"
    ].join("");
  }

  var ICON_CHAT = '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>';
  var ICON_SEND = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4z"/></svg>';
  function icon(svg) { var s = el("span"); s.innerHTML = svg; s.style.display = "flex"; return s; }  // fixed markup above, never visitor text

  // ---- start: load the agent's look. If the agent is unpublished or this site is not allowed, show nothing. -----
  api("GET", "/config/").then(build).catch(function (e) {
    if (window.console) console.warn("[ai-widget] not shown:", e.status === 403 ? "this website is not allowed" : e.message);
  });

  function build(cfg) {
    var w = cfg.widget || {};
    var theme = w.theme || {};
    var color = /^#[0-9a-fA-F]{6}$/.test(theme.primary_color || "") ? theme.primary_color : "#6366F1";
    var side = w.position === "bottom-left" ? "left" : "right";
    var dark = theme.mode === "dark" || (theme.mode === "auto" && window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
    var name = cfg.name || "Assistant";

    var host = el("div", { id: "ai-widget-host" });
    var root = host.attachShadow({ mode: "open" });
    root.appendChild(el("style", { text: css(color, side) }));
    var wrap = el("div", { "class": "w" + (dark ? " dark" : "") });
    root.appendChild(wrap);

    var launcher = el("button", { "class": "launcher", type: "button", "aria-label": "Open chat with " + name, "aria-expanded": "false" }, [icon(ICON_CHAT)]);
    var panel = el("div", { "class": "panel", role: "dialog", "aria-label": "Chat with " + name });
    panel.style.setProperty("--w", (SIZES[w.size] || SIZES.medium) + "px");

    var avatar = el("div", { "class": "avatar" });
    var avatarUrl = w.avatar_url ? safeUrl(w.avatar_url) : "";
    if (avatarUrl) avatar.appendChild(el("img", { src: avatarUrl, alt: "" }));
    else avatar.textContent = name.charAt(0).toUpperCase();
    var close = el("button", { "class": "close", type: "button", "aria-label": "Close chat", text: "×" });
    var endBtn = el("button", { "class": "endbtn", type: "button", text: "End chat", "aria-label": "End this chat", hidden: "" });
    var lead = cfg.lead && cfg.lead.enabled ? cfg.lead : null;
    var contactBtn = el("button", { "class": "endbtn", type: "button", text: "Contact us", "aria-label": "Leave your contact details" });
    if (!lead) contactBtn.hidden = true;
    panel.appendChild(el("div", { "class": "head" }, [avatar, el("div", { "class": "title" }, [el("b", { text: name }), el("small", { text: "Online" })]), contactBtn, endBtn, close]));

    var log = el("div", { "class": "log", role: "log", "aria-live": "polite" });
    var chips = el("div", { "class": "chips" });
    var input = el("textarea", { rows: "1", maxlength: "2000", placeholder: "Type your message…", "aria-label": "Your message" });
    var send = el("button", { "class": "send", type: "submit", "aria-label": "Send message" }, [icon(ICON_SEND)]);
    var form = el("form", { "class": "form" }, [input, send]);
    panel.appendChild(log);
    panel.appendChild(chips);
    panel.appendChild(form);
    if (w.show_branding !== false) panel.appendChild(el("div", { "class": "brand", text: "Powered by " + (w.brand_name || "AI Platform") }));
    wrap.appendChild(panel);
    wrap.appendChild(launcher);
    document.body.appendChild(host);

    // ---- behaviour ----
    var conversationId = store("get", CONV_KEY);
    var lastId = conversationId;   // the chat that "End chat" and the rating refer to (it survives a hand-off)
    var busy = false, opened = false, finished = false;
    endBtn.hidden = !lastId;

    function scroll() { log.scrollTop = log.scrollHeight; }

    function addText(node, text) {  // text with clickable web links, built from nodes (no innerHTML)
      var re = /(https?:\/\/[^\s<>"')]+)/g, last = 0, m;
      while ((m = re.exec(text))) {
        if (m.index > last) node.appendChild(document.createTextNode(text.slice(last, m.index)));
        var href = safeUrl(m[1]);
        if (href) node.appendChild(el("a", { href: href, target: "_blank", rel: "noopener noreferrer nofollow", text: m[1] }));
        else node.appendChild(document.createTextNode(m[1]));
        last = m.index + m[1].length;
      }
      if (last < text.length) node.appendChild(document.createTextNode(text.slice(last)));
    }

    function bubble(kind, text) {
      var b = el("div", { "class": "msg " + kind });
      addText(b, text);
      log.appendChild(b);
      scroll();
      return b;
    }

    function handoffCard(contact) {
      var rows = [];
      if (contact && contact.email && /^[^\s@<>]+@[^\s@<>]+$/.test(contact.email)) rows.push(el("a", { href: "mailto:" + encodeURI(contact.email), text: "Email " + contact.email }));
      if (contact && contact.phone && /^[+\d][\d\s().-]{3,30}$/.test(contact.phone)) rows.push(el("a", { href: "tel:" + contact.phone.replace(/[^\d+]/g, ""), text: "Call " + contact.phone }));
      var form = contact && contact.form_url ? safeUrl(contact.form_url) : "";
      if (form) rows.push(el("a", { href: form, target: "_blank", rel: "noopener noreferrer", text: "Open contact form" }));
      if (!rows.length) return;
      log.appendChild(el("div", { "class": "card" }, rows));
      scroll();
    }

    function setBusy(state) {
      busy = state;
      send.disabled = state;
      input.disabled = state;
      if (!state) input.focus();
    }

    function typing(on) {
      var existing = log.querySelector(".typing");
      if (existing) existing.parentNode.removeChild(existing);
      if (on) { log.appendChild(el("div", { "class": "msg bot typing", "aria-label": "Assistant is typing" }, [el("i"), el("i"), el("i")])); scroll(); }
    }

    function sendMessage(text) {
      text = text.trim();
      if (!text || busy) return;
      chips.style.display = "none";
      bubble("user", text);
      input.value = "";
      resize();
      setBusy(true);
      typing(true);
      var body = { message: text, visitor_id: visitorId, page_url: location.href.slice(0, 500) };
      if (conversationId) body.conversation_id = conversationId;
      api("POST", "/chat/", body).then(function (data) {
        conversationId = lastId = data.conversation_id;
        store("set", CONV_KEY, conversationId);
        endBtn.hidden = false;
        typing(false);
        bubble("bot", data.reply.content);
        if (data.handoff) { handoffCard(data.handoff_contact); conversationId = null; store("del", CONV_KEY); }
      }).catch(function (err) {
        typing(false);
        if (err.data && err.data.conversation_id) { conversationId = err.data.conversation_id; store("set", CONV_KEY, conversationId); }
        if (err.status === 404 && conversationId) {  // the stored conversation is gone: start fresh next time
          conversationId = null; store("del", CONV_KEY);
          bubble("err", "That conversation expired. Please send your message again.");
        } else if (err.status === 409) {
          conversationId = null; store("del", CONV_KEY);
          bubble("err", err.message);
          if (lastId) endBtn.hidden = false;
        } else if (err.status === 429) {
          bubble("err", "You are sending messages too quickly. Please wait a moment and try again.");
        } else if (err.status === 503 || err.status === 400) {
          bubble("err", err.message);
        } else {
          bubble("err", "Could not reach the assistant. Check your connection and try again.");
        }
        input.value = text;  // keep what the visitor wrote
        resize();
      }).then(function () { setBusy(false); });
    }

    // ---- contact form (only when the agent collects leads) ----
    var LABELS = { name: "Your name", email: "Email address", phone: "Phone number", company: "Company", requirements: "How can we help?" };
    var TYPES = { email: "email", phone: "tel" };
    var AUTOCOMPLETE = { name: "name", email: "email", phone: "tel", company: "organization" };
    var openForm = null;

    function leadForm() {
      if (!lead) return;
      if (openForm && openForm.parentNode) { openForm.querySelector("input,textarea").focus(); return; }
      var inputs = {}, errs = {};
      var rows = lead.fields.map(function (f) {
        var required = (lead.required_fields || []).indexOf(f) >= 0;
        var control = f === "requirements"
          ? el("textarea", { rows: "3", maxlength: "2000" })
          : el("input", { type: TYPES[f] || "text", maxlength: "200", autocomplete: AUTOCOMPLETE[f] || "off" });
        if (required) control.setAttribute("required", "");
        inputs[f] = control;
        errs[f] = el("span", { "class": "e", role: "alert" });
        return el("label", {}, [el("span", { text: LABELS[f] + (required ? " *" : "") }), control, errs[f]]);
      });
      var go = el("button", { "class": "go", type: "submit", text: "Send" });
      var skip = el("button", { "class": "skip", type: "button", text: "Cancel" });
      var card = el("form", { "class": "card lf", novalidate: "" }, [el("b", { text: "Leave your details and our team will contact you" })].concat(rows, [el("div", { "class": "row" }, [go, skip])]));
      openForm = card;
      skip.addEventListener("click", function () { card.parentNode.removeChild(card); });
      card.addEventListener("submit", function (e) {
        e.preventDefault();
        Object.keys(errs).forEach(function (k) { errs[k].textContent = ""; });
        var body = { visitor_id: visitorId };
        if (lastId) body.conversation_id = lastId;
        lead.fields.forEach(function (f) { body[f] = inputs[f].value.trim(); });
        go.disabled = true;
        api("POST", "/leads/", body).then(function (res) {
          card.parentNode.removeChild(card); openForm = null;
          bubble("bot", res.message || "Thank you! Our team will be in touch soon.");
        }).catch(function (err) {
          go.disabled = false;
          var d = err.data || {}, shown = false;
          lead.fields.forEach(function (f) { if (d[f]) { errs[f].textContent = [].concat(d[f])[0]; shown = true; } });
          if (!shown) bubble("err", err.status === 429 ? "Please wait a moment and try again." : (err.message || "Could not send your details."));
        });
      });
      log.appendChild(card); scroll(); card.querySelector("input,textarea").focus();
    }
    contactBtn.addEventListener("click", leadForm);

    // ---- end the chat and ask for a rating ----
    function newChat() {
      while (log.firstChild) log.removeChild(log.firstChild);
      while (chips.firstChild) chips.removeChild(chips.firstChild);
      chips.style.display = "";
      conversationId = lastId = null; finished = false; store("del", CONV_KEY);
      endBtn.hidden = true; form.style.display = ""; setBusy(false);
      showWelcome();
    }

    function afterChat(thanks) {
      if (thanks) bubble("bot", thanks);
      var again = el("button", { "class": "chip", type: "button", text: "Start a new chat" });
      again.addEventListener("click", newChat);
      var holder = el("div", { "class": "chips" }, [again]);
      log.appendChild(holder); scroll(); again.focus();
    }

    function ratingCard(id) {
      var value = 0;
      var stars = el("div", { "class": "stars", role: "group", "aria-label": "Rate this chat from 1 to 5" });
      var buttons = [1, 2, 3, 4, 5].map(function (n) {
        var b = el("button", { "class": "star", type: "button", text: "★", "aria-label": "Rate " + n + " out of 5", "aria-pressed": "false" });
        b.addEventListener("click", function () {
          value = n; go.disabled = false;
          buttons.forEach(function (x, i) { x.classList.toggle("on", i < n); x.setAttribute("aria-pressed", i + 1 === n ? "true" : "false"); });
        });
        stars.appendChild(b); return b;
      });
      var comment = el("textarea", { rows: "2", maxlength: "1000", placeholder: "Anything to add? (optional)", "aria-label": "Comment" });
      var go = el("button", { "class": "go", type: "button", text: "Send rating", disabled: "" });
      var skip = el("button", { "class": "skip", type: "button", text: "Skip" });
      var card = el("div", { "class": "card rate" }, [el("b", { text: "How was this chat?" }), stars, comment, el("div", { "class": "row" }, [go, skip])]);
      go.addEventListener("click", function () {
        if (!value) return;
        go.disabled = true;
        api("POST", "/conversations/" + encodeURIComponent(id) + "/rating/", { visitor_id: visitorId, rating: value, comment: comment.value.trim() }).then(function () {
          card.parentNode.removeChild(card); afterChat("Thank you for your feedback!");
        }).catch(function (err) { go.disabled = false; bubble("err", err.status === 429 ? "Please wait a moment and try again." : (err.message || "Could not send your rating.")); });
      });
      skip.addEventListener("click", function () { card.parentNode.removeChild(card); afterChat(""); });
      log.appendChild(card); scroll(); buttons[0].focus();
    }

    function endChat() {
      if (finished) return;
      if (!lastId) return newChat();
      var id = lastId;
      endBtn.disabled = true;
      api("POST", "/conversations/" + encodeURIComponent(id) + "/end/", { visitor_id: visitorId }).then(function () {
        finished = true; conversationId = null; store("del", CONV_KEY);
        endBtn.hidden = true; form.style.display = "none"; chips.style.display = "none";
        bubble("bot", "This chat has ended.");
        ratingCard(id);
      }).catch(function (err) {
        bubble("err", err.status === 404 ? "That conversation is no longer available." : "Could not end the chat. Please try again.");
        if (err.status === 404) newChat();
      }).then(function () { endBtn.disabled = false; });
    }
    endBtn.addEventListener("click", endChat);

    function resize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 120) + "px"; }

    function showWelcome() {
      if (cfg.welcome_message) bubble("bot", cfg.welcome_message);
      var qs = (w.suggested_questions || []).slice(0, 6);
      qs.forEach(function (q) {
        var chip = el("button", { "class": "chip", type: "button", text: q });
        chip.addEventListener("click", function () { sendMessage(q); });
        chips.appendChild(chip);
      });
    }

    function restore() {
      if (!conversationId) return showWelcome();
      api("GET", "/conversations/" + encodeURIComponent(conversationId) + "/?visitor_id=" + encodeURIComponent(visitorId)).then(function (data) {
        if (!data.messages.length) return showWelcome();
        data.messages.forEach(function (m) { bubble(m.role === "user" ? "user" : "bot", m.content); });
        if (data.status === "ended") {   // closed (by the visitor, or after being quiet for a long time): offer a fresh start
          finished = true; conversationId = null; store("del", CONV_KEY); endBtn.hidden = true; form.style.display = "none";
          afterChat("This chat has ended.");
        }
      }).catch(function () { conversationId = null; store("del", CONV_KEY); showWelcome(); });
    }

    function open() {
      panel.classList.add("open");
      launcher.classList.add("hidden-mobile");
      launcher.setAttribute("aria-expanded", "true");
      if (!opened) { opened = true; restore(); }
      input.focus();
    }
    function shut() {
      panel.classList.remove("open");
      launcher.classList.remove("hidden-mobile");
      launcher.setAttribute("aria-expanded", "false");
      launcher.focus();
    }

    launcher.addEventListener("click", function () { panel.classList.contains("open") ? shut() : open(); });
    close.addEventListener("click", shut);
    panel.addEventListener("keydown", function (e) { if (e.key === "Escape") shut(); });
    form.addEventListener("submit", function (e) { e.preventDefault(); sendMessage(input.value); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendMessage(input.value); }
    });
    input.addEventListener("input", resize);

    window.AIWidget = { open: open, close: shut, version: "1.2" };
  }
})();

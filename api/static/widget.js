/*!
 * Open Notebook chat widget.
 *
 * Embed on a website:
 *   <script src="https://notebook.example.com/widget.js"
 *           data-widget-key="onw_..." async></script>
 *
 * Optional attributes: data-position="left" (default right),
 * data-color="#2f6f4f" (button colour), data-title="Ask our docs".
 *
 * Everything is drawn inside a closed shadow root and every piece of text
 * from the server is inserted with textContent, never as HTML. The
 * conversation lives only in this page (sessionStorage); the server keeps no
 * chat history for widget visitors.
 */
(function () {
  "use strict";
  var script = document.currentScript;
  if (!script) return;
  var key = script.getAttribute("data-widget-key") || "";
  if (!/^onw_[A-Za-z0-9_-]{40,64}$/.test(key)) {
    if (window.console) console.warn("Open Notebook widget: missing or malformed data-widget-key");
    return;
  }
  var base = (script.getAttribute("data-server") || new URL(script.src, location.href).origin).replace(/\/+$/, "");
  var position = script.getAttribute("data-position") === "left" ? "left" : "right";
  var color = script.getAttribute("data-color") || "";
  if (!/^#[0-9a-fA-F]{3,8}$/.test(color)) color = "#2f6f4f";
  var storeKey = "open-notebook-widget:" + key.slice(-8);
  var history = [];
  try {
    history = JSON.parse(sessionStorage.getItem(storeKey) || "[]");
    if (!Array.isArray(history)) history = [];
  } catch (e) {
    history = [];
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function request(path, body) {
    var controller = typeof AbortController === "function" ? new AbortController() : null;
    var timer = controller ? setTimeout(function () { controller.abort(); }, 120000) : null;
    return fetch(base + path, {
      method: body ? "POST" : "GET",
      mode: "cors",
      credentials: "omit",
      headers: body
        ? { "Content-Type": "application/json", "X-Widget-Key": key }
        : { "X-Widget-Key": key },
      body: body ? JSON.stringify(body) : undefined,
      signal: controller ? controller.signal : undefined,
    }).then(function (response) {
      if (timer) clearTimeout(timer);
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) {
          var error = new Error(
            response.status === 429
              ? (data.detail || "Too many questions right now. Try again shortly.")
              : response.status === 401
              ? "This chat is not available on this page."
              : "Something went wrong. Please try again."
          );
          throw error;
        }
        return data;
      });
    });
  }

  var host = el("div");
  host.setAttribute("data-open-notebook-widget", "");
  var root = host.attachShadow ? host.attachShadow({ mode: "closed" }) : host;
  var style = el("style");
  style.textContent =
    ":host{all:initial}" +
    ".wrap{position:fixed;bottom:20px;" + position + ":20px;z-index:2147483000;font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:#1f2421}" +
    ".bubble{width:56px;height:56px;border-radius:50%;border:0;cursor:pointer;background:" + color + ";color:#fff;font-size:24px;box-shadow:0 4px 14px rgba(0,0,0,.25)}" +
    ".bubble:focus-visible,.send:focus-visible,.close:focus-visible{outline:3px solid #9cc4ff;outline-offset:2px}" +
    ".panel{position:absolute;bottom:68px;" + position + ":0;width:min(380px,calc(100vw - 40px));height:min(520px,calc(100vh - 110px));background:#fff;border-radius:14px;box-shadow:0 10px 40px rgba(0,0,0,.25);display:none;flex-direction:column;overflow:hidden}" +
    ".panel.open{display:flex}" +
    ".head{display:flex;align-items:center;justify-content:space-between;padding:12px 14px;background:" + color + ";color:#fff;font-weight:600}" +
    ".close{background:transparent;border:0;color:#fff;font-size:20px;cursor:pointer}" +
    ".log{flex:1;overflow:auto;padding:12px 14px;display:flex;flex-direction:column;gap:10px}" +
    ".msg{white-space:pre-wrap;word-wrap:break-word;padding:8px 11px;border-radius:10px;max-width:88%}" +
    ".user{align-self:flex-end;background:#e8efe9}" +
    ".bot{align-self:flex-start;background:#f4f4f2}" +
    ".err{align-self:stretch;background:#fbe9e7;color:#8a1c0b}" +
    ".cites{margin:6px 0 0;padding-left:18px;font-size:12px;color:#55605a}" +
    ".form{display:flex;gap:8px;padding:10px;border-top:1px solid #e6e6e3}" +
    ".input{flex:1;resize:none;border:1px solid #cfd4d0;border-radius:8px;padding:8px;font:inherit;min-height:38px;max-height:120px}" +
    ".send{border:0;border-radius:8px;padding:0 14px;background:" + color + ";color:#fff;cursor:pointer;font:inherit}" +
    ".send[disabled]{opacity:.6;cursor:default}" +
    ".foot{font-size:11px;color:#7a837d;text-align:center;padding:0 0 8px}";
  root.appendChild(style);

  var wrap = el("div", "wrap");
  var panel = el("div", "panel");
  panel.setAttribute("role", "dialog");
  var head = el("div", "head");
  var title = el("span", "", script.getAttribute("data-title") || "Ask");
  var close = el("button", "close", "×");
  close.setAttribute("aria-label", "Close chat");
  head.appendChild(title);
  head.appendChild(close);
  var log = el("div", "log");
  log.setAttribute("aria-live", "polite");
  var form = el("form", "form");
  var input = el("textarea", "input");
  input.setAttribute("rows", "1");
  input.setAttribute("maxlength", "4000");
  input.setAttribute("aria-label", "Your question");
  input.setAttribute("placeholder", "Ask a question…");
  var send = el("button", "send", "Send");
  send.setAttribute("type", "submit");
  form.appendChild(input);
  form.appendChild(send);
  var foot = el("div", "foot", "Answers come from a curated notebook and may contain mistakes.");
  panel.appendChild(head);
  panel.appendChild(log);
  panel.appendChild(form);
  panel.appendChild(foot);
  var bubble = el("button", "bubble", "✉");
  bubble.setAttribute("aria-label", "Open chat");
  bubble.setAttribute("aria-expanded", "false");
  wrap.appendChild(panel);
  wrap.appendChild(bubble);
  root.appendChild(wrap);

  function addMessage(kind, text, citations) {
    var node = el("div", "msg " + kind, text);
    if (citations && citations.length) {
      var list = el("ol", "cites");
      citations.forEach(function (c) {
        var item = el("li", "", String(c.title || ""));
        item.value = Number(c.number) || 0;
        list.appendChild(item);
      });
      node.appendChild(list);
    }
    log.appendChild(node);
    log.scrollTop = log.scrollHeight;
    return node;
  }

  function save() {
    try {
      sessionStorage.setItem(storeKey, JSON.stringify(history.slice(-20)));
    } catch (e) { /* storage may be unavailable */ }
  }

  var loaded = false;
  function load() {
    if (loaded) return;
    loaded = true;
    request("/api/widgets/public/config")
      .then(function (config) {
        if (!script.getAttribute("data-title")) title.textContent = config.title || "Ask";
        if (!history.length && config.welcome_message) addMessage("bot", config.welcome_message);
      })
      .catch(function (error) { addMessage("err", error.message); });
    history.forEach(function (turn) {
      addMessage(turn.role === "user" ? "user" : "bot", turn.content, turn.citations);
    });
  }

  function toggle(open) {
    panel.classList.toggle("open", open);
    bubble.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) {
      load();
      input.focus();
    }
  }

  bubble.addEventListener("click", function () { toggle(!panel.classList.contains("open")); });
  close.addEventListener("click", function () { toggle(false); bubble.focus(); });
  input.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event("submit"));
    }
    if (event.key === "Escape") toggle(false);
  });
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    var message = input.value.trim();
    if (!message || send.disabled) return;
    input.value = "";
    addMessage("user", message);
    var pending = addMessage("bot", "…");
    send.disabled = true;
    var past = history.map(function (t) { return { role: t.role, content: t.content }; });
    request("/api/widgets/public/chat", { message: message, history: past.slice(-12) })
      .then(function (data) {
        log.removeChild(pending);
        addMessage("bot", data.answer || "", data.citations || []);
        history.push({ role: "user", content: message });
        history.push({ role: "assistant", content: data.answer || "", citations: data.citations || [] });
        save();
      })
      .catch(function (error) {
        log.removeChild(pending);
        addMessage("err", error.message);
      })
      .then(function () {
        send.disabled = false;
        input.focus();
      });
  });

  if (document.body) document.body.appendChild(host);
  else document.addEventListener("DOMContentLoaded", function () { document.body.appendChild(host); });
})();

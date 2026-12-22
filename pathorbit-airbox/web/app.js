/* 空投箱 · AI 文件中转 —— 面板交互（纯本地 HTTP API + 会话头） */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const TOKEN = new URLSearchParams(location.search).get("t") || "";

  const CATS = {
    all: "全部", document: "文档", code: "代码", image: "图片",
    data: "数据", media: "音视频", text: "文本", other: "其他",
  };
  const EXT_ABBR = {
    pdf: "PDF", docx: "DOC", doc: "DOC", xlsx: "XLS", xls: "XLS", pptx: "PPT", ppt: "PPT",
    md: "MD", markdown: "MD", txt: "TXT", py: "PY", js: "JS", ts: "TS", jsx: "JSX", tsx: "TSX",
    html: "HTML", htm: "HTML", css: "CSS", json: "JSON", yaml: "YAML", yml: "YAML", csv: "CSV",
    png: "PNG", jpg: "JPG", jpeg: "JPG", webp: "WEBP", gif: "GIF", svg: "SVG", ico: "ICO",
    mp4: "MP4", mov: "MOV", webm: "WEBM", mp3: "MP3", wav: "WAV", zip: "ZIP", db: "DB", sqlite: "DB",
  };
  const AUDIO_EXTS = new Set([".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac"]);

  const state = {
    tool: "", project: "", root: "", folderRoot: "", onlyPin: false, query: "", category: "", folder: "", sort: "mtime", showAll: false,
    items: [], pinnedItems: [], total: 0, pinnedTotal: 0, hasMore: false, hiddenCount: 0, limit: 60,
    selectedPath: "", revision: 0,
    sources: [], pins: [], config: {}, hotkeyStatus: { ok: true, text: "" },
    loadSeq: 0, previewSeq: 0, previewAbort: null,
    pinnedOpen: localStorage.getItem("airbox_pinned_open") === "1",
    setupCandidates: [],
  };

  // ---------------------------------------------------------------- 基础工具
  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function fmtTime(ts) {
    if (!ts) return "";
    const d = new Date(ts * 1000), now = new Date();
    const hhmm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
    if (d.toDateString() === now.toDateString()) return `今天 ${hhmm}`;
    const y = new Date(Date.now() - 86400000);
    if (d.toDateString() === y.toDateString()) return `昨天 ${hhmm}`;
    return `${d.getMonth() + 1}/${d.getDate()} ${hhmm}`;
  }
  function fmtSize(n) {
    if (!n) return "0 B";
    const u = ["B", "KB", "MB", "GB", "TB"];
    let i = 0, v = Number(n);
    while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
    return `${v.toFixed(i ? 1 : 0)} ${u[i]}`;
  }
  function extAbbr(ext) {
    const e = (ext || "").replace(".", "").toLowerCase();
    return (EXT_ABBR[e] || e.slice(0, 4) || "FILE").toUpperCase();
  }
  function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }
  const enc = encodeURIComponent;

  let toastTimer = null;
  function toast(msg, kind) {
    const t = $("toast");
    t.textContent = msg;
    t.className = "toast show" + (kind === "error" ? " error" : "");
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.className = "toast"; }, kind === "error" ? 3000 : 1800);
  }
  function setStatus(text, warn) {
    const s = $("status");
    s.textContent = text;
    s.className = warn ? "warn" : "";
  }

  // ---------------------------------------------------------------- API
  function qs(params) {
    const u = new URLSearchParams();
    Object.entries(params || {}).forEach(([k, v]) => {
      if (v !== null && v !== undefined && v !== "") u.append(k, v);
    });
    const s = u.toString();
    return s ? "?" + s : "";
  }
  async function rawFetch(path, opts) {
    const headers = Object.assign({ "X-Airbox-Session": TOKEN }, (opts && opts.headers) || {});
    const r = await fetch(path, Object.assign({ cache: "no-store" }, opts, { headers }));
    let data = null;
    try { data = await r.json(); } catch (e) { data = null; }
    if (!r.ok) {
      const msg = (data && data.error) || `请求失败 (${r.status})`;
      const err = new Error(msg);
      err.status = r.status;
      err.item = data?.item;
      throw err;
    }
    return data || {};
  }
  const apiGet = (path, params) => rawFetch(path + qs(params));
  const apiPost = (path, body) => rawFetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });

  // ---------------------------------------------------------------- 视图切换
  function showView(id) {
    document.querySelector(".searchbar").hidden = id !== "view-main";
    $("rail-toggle").hidden = id !== "view-main";
    if (id !== "view-main") { clearPreview(); dropTiles(); }
    ["view-setup", "view-main", "view-settings"].forEach((v) => { $(v).hidden = v !== id; });
  }

  function renderHotkeyBadge() {
    const b = $("hotkey-badge"), st = state.hotkeyStatus || {};
    const combo = st.ok && st.active ? st.active.split("+").map(p =>
      p.toLowerCase()==="space" ? "空格" : p[0].toUpperCase()+p.slice(1)).join(" + ") : "";
    b.hidden = false;
    b.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><rect x="2" y="5" width="20" height="14" rx="3"/><path d="M6 9h.1M10 9h.1M14 9h.1M18 9h.1M6 12h.1M10 12h.1M14 12h.1M18 12h.1M8 15h8"/></svg>';
    b.title = "快捷键说明 (F1) · " + (st.text || combo);
    b.className = "hotkey-badge icon-btn" + (!st.ok || st.fallback ? " warn" : "");
    $("active-key").textContent = combo || "请查看托盘";
  }

  function applyState(st) {
    if (state.sources.some(s=>!st.sources?.some(t=>t.root===s.root))) previews.clear();
    state.sources = st.sources || [];
    state.pending = st.pending || [];
    for (const [key,it] of basket) if (!state.sources.some(s => s.root === it.root)) basket.delete(key);
    syncBasket();
    if (state.root && !state.sources.some(s => s.root === state.root)) {
      state.root = state.folder = state.folderRoot = "";
    }
    renderOrigins();
    state.pins = st.pins || [];
    state.config = st.config || {};
    state.hotkeyStatus = st.hotkey_status || { ok: true, text: "" };
    if (typeof st.revision === "number") state.revision = st.revision;
    renderHotkeyBadge();
    $("stat-sources").textContent = state.sources.length ? `${state.sources.length} 个来源` : "未关联来源";
  }
  async function refreshState() {
    const st = await apiGet("/api/state");
    applyState(st);
    return st;
  }

  // ---------------------------------------------------------------- 首次设置
  const extraTools = {"qwen": "千问", "codebuddy": "CodeBuddy", "qoder": "Qoder", "minimax": "MiniMax Code", "comate": "Comate", "autoclaw": "AutoClaw", "deepseek": "DeepSeek Harness", "copilot": "Copilot", "catpaw": "CatPaw", "bettbox": "Bettbox", "foxwrite": "FoxWrite", "openpencil": "OpenPencil", "quark": "夸克", "aistudio": "AI图片工作台", "voicestudio": "VoiceStudio", "yuanbao": "腾讯元宝", "kimi": "Kimi", "gemini": "Gemini", "grok": "Grok", "ollama": "Ollama", "lmstudio": "LM Studio", "cherry": "Cherry Studio", "kiro": "Kiro", "opencode": "OpenCode", "antigravity": "Antigravity", "openclaw": "OpenClaw", "coze": "Coze", "ima": "ima", "comfyui": "ComfyUI", "jimeng": "即梦", "tabbit": "Tabbit", "lingguang": "灵光", "tongyi": "通义灵码", "monica": "Monica", "chatbox": "Chatbox", "zhipu": "智谱清言", "perplexity": "Perplexity"};
  const choices = [...Object.keys(extraTools),"custom","codex","claude","workbuddy","zcode","doubao","cursor","trae","windsurf","chatgpt","downloads"];
  function options(tool) {
    return [...new Set([tool,...choices])].map(t => '<option value="'+esc(t)+'">'+esc(toolLabel(t))+'</option>').join("");
  }

  const folderKey = path => path.replace(/\//g,"\\").replace(/\\+$/,"").toLowerCase();

  const leadOnly = c => ["dialog","name"].includes(c.kind) ||
    (!c.kind && /Windows 文件对话框|同名文件夹|文档中的 Codex/.test(c.basis || ""));
  const sourceKind = c => ({tasks:"任务根目录",save:"保存设置",workspace:"项目工作区",
    name:"仅同名",dialog:"仅访问过",shared:"共享或未分配"})[c.kind] || (leadOnly(c) ? "待核实" : "");

  function showChoices(prefix, tool = "") {
    const box = $(prefix+"-candidates");
    const items = state.setupCandidates;
    const label = toolLabel(tool);
    const rows = items.map((c,i)=>({c,i})).filter(({c})=>
      !tool || [tool,"custom","downloads"].includes(c.tool));
    const priority = c => c.assisted ? -1 : leadOnly(c) ? 4 : c.tool==="downloads" ? 3 : c.tool==="custom" ? 2 : 0;
    rows.sort((a,b)=>priority(a.c)-priority(b.c));
    const known = tool && items.some(c=>c.tool===tool && !leadOnly(c));
    $(prefix+"-scope").textContent = tool ? label+" · 可选目录" : "候选文件夹";
    const suggested = rows.filter(({c})=>!c.pending && !c.touched && !leadOnly(c) && (c.assisted || ["tasks","save","workspace"].includes(c.kind)) && !["custom","downloads"].includes(c.tool));
    const pick = $(prefix+"-suggested");
    pick.hidden = !suggested.length;
    pick.textContent = "勾选保存位置和工作区 ("+suggested.length+")";
    pick.onclick = () => {
      for (const {c} of suggested) c.checked = true;
      showChoices(prefix,tool);
    };
    const others = items.filter(c=>c.checked && !rows.some(row=>row.c===c));
    const link = $(prefix+"-others");
    link.hidden = !others.length;
    link.textContent = "另已选 "+others.length+" 项 · "+[...new Set(others.map(c=>toolLabel(c.tool)))].join("、")+"    查看全部 →";
    link.onclick = () => $(prefix+"-all").click();
    $(prefix+"-why").textContent = tool && !known ?
      "尚未核实 "+label+" 保存位置。仅访问过的目录可能是素材所在处，不会批量勾选。" :
      "确认后会收录所选目录及其子目录，可能包含素材。访问记录和同名目录只作为线索。";
    const leads = rows.filter(({c})=>leadOnly(c) && !c.checked && !c.pending);
    const renderRows = list => list.map(({c,i})=>candidateHTML(c,i,prefix)).join("");
    box.innerHTML = renderRows(rows.filter(row=>!leads.includes(row))) +
      (leads.length ? '<details class="clue-list"><summary>其他线索 · 未核实保存位置 ('+leads.length+')</summary>'+renderRows(leads)+'</details>' : "") ||
        '<div class="hint">暂无可选目录。试试「最近使用」或「浏览…」。</div>';
    box.scrollTop = 0;
    if (tool) for (const {c,i} of rows) {
      if (c.tool !== "custom" || c.checked) continue;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "assign-folder";
      button.textContent = "选为 "+label+" 的目录";
      button.onclick = () => {
        Object.assign(c,{tool,tool_label:label,checked:true,basis:"你指定的 "+label+" 目录"});
        showChoices(prefix,tool);
        countPicked();
      };
      box.querySelector('[data-choose="'+i+'"]').before(button);
    }
    countPicked();
  }

  async function discoverLocal(prefix) {
    const host = $(prefix+"-tools"), select = $(prefix+"-tool");
    const input = $(prefix === "setup" ? "setup-custom-path" : "new-root");
    const all = $(prefix+"-all"), recent = $(prefix+"-recent");
    all.disabled = recent.disabled = true;
    host.dataset.active = "";
    all.onclick = () => {
      host.dataset.active = "";
      select.value = "custom";
      select.dispatchEvent(new Event("change"));
      showChoices(prefix);
    };
    recent.onclick = async () => {
      const items = state.setupCandidates;
      recent.disabled = true;
      try {
        const res = await apiGet("/api/recent-folders");
        if (items !== state.setupCandidates) return;
        const seen = new Set([...items.map(c=>folderKey(c.path)), ...state.sources.map(s=>folderKey(s.root))]);
        const extra = res.items.filter(c=>!seen.has(folderKey(c.path)));
        items.unshift(...extra);
        showChoices(prefix,host.dataset.active);
        $(prefix+"-why").textContent = extra.length ?
          "已列出 "+extra.length+" 个最近使用的文件夹。请核对归属，确认前不会索引。" :
          "没有更多可用的最近目录。可以点「浏览…」直接选择。";
      } catch(e) { toast("无法读取最近目录，请用浏览选择","error"); }
      finally { recent.disabled = false; }
    };
    host.textContent = "正在检测本机工具…";
    select.innerHTML = options("custom");
    let res;
    try { res = await apiGet("/api/candidates"); }
    catch (e) { host.textContent = "检测未完成，可手动选择工具和目录"; return []; }
    finally { all.disabled = recent.disabled = false; }
    host.replaceChildren();
    for (const t of res.tools || []) {
      const b = document.createElement("button");
      b.className = "detected";
      b.innerHTML = "<strong>"+esc(t.label)+"</strong><small>"+esc(t.basis)+"</small>";
      const found = (res.items || []).filter(c=>c.tool===t.tool);
      const known = found.filter(c=>!leadOnly(c) && !c.already_added);
      b.title = "查看 "+t.label+" 的可选目录";
      const hint = document.createElement("span");
      hint.textContent = known.length ? (known.length===1 ? sourceKind(known[0]) || "查看目录" : known.length+" 个候选目录") :
        found.some(c=>c.already_added) ? "已关联" : "保存位置待核实";
      if (known.length) b.title = known.map(c=>c.path).join("\n");
      b.append(hint);
      b.onclick = () => {
        host.dataset.active = t.tool;
        select.value = t.tool;
        select.dispatchEvent(new Event("change"));
        input.placeholder = "为 "+t.label+" 选择输出文件夹";
        showChoices(prefix,t.tool);
      };
      b.dataset.tool = t.tool;
      host.append(b);
    }
    select.onchange = () => {
      input.placeholder = "为 "+toolLabel(select.value)+" 指定文件夹";
      if (host.dataset.active && host.dataset.active!==select.value) {
        host.dataset.active = "";
        showChoices(prefix);
      }
      for (const b of host.children) b.setAttribute("aria-pressed",String(b.dataset.tool===select.value));
    };
    if (!host.children.length) host.textContent = "没有发现已知工具，可手动指定。";
    const items = (res.items || []).filter(c=>!c.already_added);
    for (const old of state.pending) {
      const existing = items.find(c=>folderKey(c.path)===folderKey(old.real_root));
      if (existing) existing.pending = true;
      else items.push({path:old.root, pending:true, name:old.name, tool:"custom",
        tool_label:"自定义", basis:"旧目录待确认 · 勾选后重新关联"});
    }
    return items;
  }

  async function showSetup() {
    showView("view-setup");
    $("review").hidden = !state.pending.length;
    $("review").textContent = "有 "+state.pending.length+" 个旧目录待确认，已停止监听并隐藏。勾选需要保留的目录并指定工具，未选目录留在设置中。";
    $("setup-start").disabled = true;
    const items = await discoverLocal("setup");
    $("setup-start").disabled = false;
    state.setupCandidates = items.map((c) => Object.assign({}, c, { checked: false }));
    renderSetupCandidates();
    countPicked();
  }

  function countPicked() {
    const n = state.setupCandidates.filter(c=>c.checked).length;
    $("setup-start").textContent = !$("setup-others").hidden ? "核对全部所选（"+n+"）" : n ? "确认并开始使用（"+n+"）" : "开始使用";
    $("setup-start").disabled = !n;
    $("btn-add-candidates").textContent = !$("settings-others").hidden ? "核对全部所选（"+n+"）" : n ? "添加所选目录（"+n+"）" : "添加所选目录";
    $("btn-add-candidates").disabled = !n;
  }

  function candidateHTML(c, i, prefix) {
    return `<div class="candidate-row"><label class="candidate-item">
      <input type="checkbox" data-cand="${prefix}" data-idx="${i}" ${c.checked ? "checked" : ""}>
      <div class="candidate-main">
        <div class="candidate-top">
          <span class="candidate-name">${esc(c.name || c.path)}</span>
          ${!c.assisted && sourceKind(c) ? '<span class="tool-badge">'+esc(sourceKind(c))+'</span>' : ""}
          ${c.assisted ? '<span class="tool-badge">AI 代填</span>' : ""}
          ${c.pending ? '<span class="tool-badge">待确认</span>' : ""}
          ${c.already_added ? '<span class="tool-badge">已关联</span>' : ""}
        </div>
        <div class="candidate-path">${esc(c.path)}</div>
        <div class="candidate-basis">依据：${esc(c.basis || "手动填写")}</div>
      </div>
    </label><select class="candidate-tool" aria-label="目录所属工具" data-choose="${i}">${options(c.tool)}</select></div>`;
  }

  function renderSetupCandidates() {
    showChoices("setup",$("setup-tools").dataset.active);
  }

  async function addCustomTo(prefix, inputId, candidatesArr, renderFn) {
    const v = $(inputId).value.trim();
    if (!v) return;
    const norm = (s) => String(s).replace(/[\\/]+/g, "\\").replace(/\\+$/, "").toLowerCase();
    const dup = candidatesArr.find((c) => norm(c.path) === norm(v));
    const tool = $("setup-tool").value || "custom";
    if (dup) { if (tool !== "custom") Object.assign(dup,{tool,tool_label:toolLabel(tool),name:dup.path.split(/[\\/]/).pop(),basis:"手动指定工具"});
      dup.checked = true; $(inputId).value = ""; renderFn(); countPicked(); return; }
    const label = v.split(/[\\/]/).filter(Boolean).pop() || v;
    candidatesArr.push({
      path: v, name: label, tool, tool_label: toolLabel(tool),
      basis: "手动填写的路径", checked: true,
    });
    $(inputId).value = "";
    renderFn(); countPicked();
  }

  function reviewOthers(prefix) {
    if ($(prefix+"-others").hidden) return false;
    $(prefix+"-all").click();
    toast("已展开所有工具，请核对勾选项后确认");
    return true;
  }

  async function setupStart() {
    if (reviewOthers("setup")) return;
    const picked = state.setupCandidates.filter((c) => c.checked);
    let ok = 0, fail = 0;
    const skipped = new Set(state.sources.map((s) => s.root));
    for (const c of picked) {
      if (skipped.has(c.path)) continue;
      try {
        const r = await apiPost("/api/sources/add", { path: c.path, name: c.name, tool: c.tool, basis: c.basis });
        if (r.ok) ok++; else fail++;
      } catch (e) { fail++; }
    }
    if (fail) {
      toast("有 "+fail+" 项未能添加，请检查目录或取消勾选","error");
      return;
    }
    try { await apiPost("/api/config", { setup_done: true, source_reviewed: true }); }
    catch(e) { toast("未保存设置，请重试","error"); return; }
    await enterMain();
    if (ok || fail) toast(fail ? `已关联 ${ok} 个，${fail} 个添加失败` : `已关联 ${ok} 个文件夹，正在索引…`, fail ? "error" : "ok");
  }

  // ---------------------------------------------------------------- 主视图
  async function enterMain(ready = false) {
    showView("view-main");
    if (!ready) await refreshState();
    await Promise.all([loadFolders(), loadStats(), load(true)]);
    setStatus("就绪 · 按 Esc 可收起到托盘");
  }

  function renderCats() {
    const el = $("cats");
    el.innerHTML = "";
    Object.entries(CATS).forEach(([key, label]) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "chip" + (state.category === key || (!state.category && key === "all") ? " active" : "");
      b.textContent = label;
      b.onclick = () => {
        state.category = key === "all" ? "" : key;
        renderCats();
        load(true);
      };
      el.appendChild(b);
    });
  }

  function sourceTitle(root) {
    const src = state.sources.find(s => s.root === root);
    if (src?.direct) return toolLabel(src.tool);
    if (!src) return "未关联";
    const same = state.sources.filter(s => s.name === src.name && s.tool === src.tool);
    return (src.name.startsWith(toolLabel(src.tool)+" · ") || src.name===toolLabel(src.tool) ? src.name : toolLabel(src.tool) + " · " + src.name) + (same.length > 1 ? " #" + (same.indexOf(src)+1) : "");
  }

  let grid = false;
  const previews = new Map();
  function dropTiles() {
    tiles.disconnect();
    queued.clear();
    previews.clear();
    $("list").replaceChildren();
  }
  const queued = new Set();
  let decoding = 0;
  function fillTiles() {
    while (decoding < 2 && queued.size) {
      const target = queued.values().next().value;
      queued.delete(target);
      if (!target.isConnected || document.hidden) continue;
      const row = target.closest(".item");
      const it = row && findItem(row.dataset.path);
      if (!it) continue;
      const cacheKey = JSON.stringify([it.path,it.size,it.mtime,it.root,grid]);
      if (previews.has(cacheKey)) {
        const cached = previews.get(cacheKey);
        previews.delete(cacheKey);
        previews.set(cacheKey,cached);
        target.replaceChildren(cached);
        continue;
      }
      const img = document.createElement("img");
      img.alt = "";
      img.draggable = false;
      img.decoding = "async";
      decoding++;
      img.onload = img.onerror = () => {
        decoding--;
        img.onload = img.onerror = null;
        fillTiles();
        if (!img.naturalWidth || !target.isConnected || document.hidden ||
            $("view-main").hidden || !target.hasAttribute("data-visible")) return;
        previews.set(cacheKey,img);
        while (previews.size > 16) previews.delete(previews.keys().next().value);
        target.replaceChildren(img);
      };
      img.src = "/api/thumbnail?size=" + (grid ? "tile" : "icon") +
        "&path=" + enc(target.closest(".item").dataset.path);
    }
  }
  const tiles = new IntersectionObserver(entries => {
    for (const {target,isIntersecting} of entries) {
      target.toggleAttribute("data-visible",isIntersecting);
      if (isIntersecting) queued.add(target);
      else {
        queued.delete(target);
        if (target.querySelector("img")) target.innerHTML = glyph("image");
      }
    }
    fillTiles();
  }, {root:$("list"), rootMargin:"50px"});

  function watchTiles() {
    tiles.disconnect();
    queued.clear();
    if (document.hidden || $("view-main").hidden) return;
    for (const el of $("list").querySelectorAll('.item-icon[data-cat="image"]')) {
      tiles.observe(el);
    }
  }

  function setLayout(next) {
    grid = next;
    $("list").classList.toggle("gallery",grid);
    $("tiles").setAttribute("aria-pressed",String(grid));
    $("rows").setAttribute("aria-pressed",String(!grid));
    renderList();
    $("list").querySelector(".selected")?.scrollIntoView({block:"nearest"});
  }

  let undoTimer, undoEntries;
  function forgetUndo() {
    clearTimeout(undoTimer);
    undoEntries = null;
    $("undo").hidden = true;
  }

  function bindWorkspace() {
    $("tiles").onclick = () => setLayout(true);
    $("rows").onclick = () => setLayout(false);
    $("dismiss").onclick = () => { clearPreview(); $("list").focus(); };
    $("undo").onclick = () => {
      for (const [key,it] of undoEntries || []) {
        if (basket.size < 100 && !basket.has(key) && state.sources.some(s=>s.root===it.root)) basket.set(key,it);
      }
      forgetUndo(); syncBasket();
    };
    $("fields").onchange = () => {
      $("q").placeholder = $("fields").value==="path" ? "搜索文件名或目录" : "搜索文件、目录或正文";
      if (state.query) load(true);
    };
    $("compact").onclick = async () => {
      const btn = $("compact");
      btn.disabled = true;
      btn.textContent = "整理中…";
      try {
        const r = await apiPost("/api/compact",{});
        $("disk").textContent = "索引数据库  " + fmtSize(r.bytes);
        toast("整理完成，原件未改动","ok");
      } catch(e) { toast(e.message,"error"); }
      finally {btn.disabled = false;btn.textContent = "压缩旧索引";}
    };
  }


  const basket = new Map();
  const shapes = {
    image:"M3 5h18v14H3z M3 16l5-5 4 4 3-3 6 6 M16 9h.1",
    code:"M8 6l-6 6 6 6M16 6l6 6-6 6M14 4l-4 16",
    data:"M3 4h18v16H3z M3 10h18M3 15h18M10 4v16",
    media:"M4 4h16v16H4z M10 8l6 4-6 4z",
    document:"M5 2h9l5 5v15H5z M14 2v6h5M8 12h8M8 16h6",
    text:"M5 2h14v20H5z M8 7h8M8 11h6M8 15h8",
    clock:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v6l4 2",
    folder:"M3 5h7l2 3h9v12H3z",
    tool:"M12 2l9 5v10l-9 5-9-5V7z M3 7l9 5 9-5M12 12v10",
    plus:"M5 12h14M12 5v14", check:"M4 12l5 5L20 6",
    other:"M5 2h9l5 5v15H5z M14 2v6h5"
  };
  function glyph(key) {
    return '<svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="'+(shapes[key] || shapes.other)+'"/></svg>';
  }

  function renderOrigins() {
    const nav = $("origins");
    nav.replaceChildren();
    const tools = new Set(state.sources.map(s=>s.tool));
    const projects = new Set(state.sources.map(s=>s.project).filter(Boolean));
    if ((state.tool && !tools.has(state.tool)) || (state.project && !projects.has(state.project))) {
      state.tool = state.project = state.folder = state.folderRoot = "";
    }
    function group(label) {
      const h = document.createElement("div");
      h.className = "rail-title";
      h.textContent = label;
      nav.append(h);
    }
    function choice(label,icon,tool="",project="") {
      const b = document.createElement("button");
      b.className = "nav";
      const active = state.tool === tool && state.project === project;
      b.setAttribute("aria-pressed", String(active));
      b.innerHTML = glyph(icon)+"<span>"+esc(label)+"</span>";
      b.title = label;
      if (active) $("scope").textContent = label;
      b.onclick = () => {
        state.tool = tool; state.project = project;
        state.folder = state.folderRoot = "";
        if (!project && !tool) {
          state.category = state.query = $("q").value = "";
          $("btn-clear").hidden = true;
          state.showAll = state.onlyPin = false;
          $("only-pin").classList.remove("active");
          state.sort = $("sort").value = "mtime";
          renderCats();
        }
        renderOrigins(); loadFolders(); load(true);
        $("view-main").classList.remove("show-rail");
      };
      nav.append(b);
    }
    choice("最近文件","clock");
    group("已关联工具");
    for (const tool of tools) choice(toolLabel(tool),"tool",tool);
    const add = document.createElement("button");
    add.className = "nav add-source";
    add.innerHTML = glyph("plus")+"检测并添加工具";
    add.onclick = () => openSettings(true);
    nav.append(add);
    group("项目");
    for (const project of projects) choice(project,"folder","",project);
    if (!projects.size) {
      const b = document.createElement("button");
      b.className = "nav"; b.textContent = "＋  设置项目归属";
      b.onclick = () => openSettings(false); nav.append(b);
    }
  }

  function syncBasket() {
    const entries = [...basket.values()];
    $("amount").textContent = entries.length;
    $("basket-items").innerHTML = entries.map((it,i) =>
      '<div class="parcel'+(it.changed ? ' changed' : '')+'" title="'+esc(it.path)+'">'+glyph(it.category)+'<span>'+(it.changed?'已变化 · ':'')+esc(it.name)+
      '</span><button class="icon-btn" data-remove="'+i+'" aria-label="移除 '+esc(it.name)+'">×</button></div>').join("");
    $("basket-empty").hidden = !!entries.length;
    for (const id of ["batch","take","empty"]) $(id).disabled = !entries.length || (id !== "empty" && entries.some(it=>!it.version || it.changed));
    for (const b of document.querySelectorAll("[data-add]")) {
      const on = basket.has(b.closest(".item").dataset.path);
      b.setAttribute("aria-pressed",String(on));
      b.title = on ? "从中转区移除" : "加入中转区";
      b.innerHTML = glyph(on ? "check" : "plus");
    }
  }

  async function collect(it) {
    if (basket.has(it.path)) return;
    if (basket.size >= 100) return toast("中转区一次最多放 100 项");
    const {path,name,category,root} = it;
    const entry = {path,name,category,root};
    forgetUndo();
    basket.set(path,entry);
    syncBasket();
    try {
      const data = await apiPost("/api/collect",{path,size:it.size,mtime:it.mtime});
      if (basket.get(path) !== entry) return;
      entry.version = data.version;
    } catch (err) {
      if (basket.get(path) !== entry) return;
      basket.delete(path);
      toast(err.message,"error");
    }
    syncBasket();
    $("basket-items").scrollTop = $("basket-items").scrollHeight;
  }

  function batchPayload() {
    return {paths:[...basket.keys()],versions:[...basket.values()].map(it=>it.version)};
  }
  function transferError(err, payload) {
    const item = basket.get(payload.paths?.[err.item]);
    if (item && item.version === payload.versions[err.item]) {
      item.changed = true;
      syncBasket();
      $("basket-items").querySelector(".changed")?.scrollIntoView({block:"nearest"});
    }
    toast(err.message,"error");
  }
  function bindBasket() {
    $("basket-items").onclick = e => {
      const b = e.target.closest("[data-remove]");
      if (b) { basket.delete([...basket.keys()][Number(b.dataset.remove)]); syncBasket(); }
    };
    $("empty").onclick = () => {
      forgetUndo();
      undoEntries = [...basket].filter(([,it]) => it.version);
      basket.clear(); syncBasket();
      $("undo").hidden = !undoEntries.length;
      undoTimer = setTimeout(forgetUndo,10000);
    };
    $("batch").onclick = async () => {
      const payload = batchPayload();
      try {
        await apiPost("/api/copy_file",payload);
        toast("已复制 "+payload.paths.length+" 个文件，可在目标程序粘贴","ok");
      } catch(e) { transferError(e,payload); }
    };
    $("take").onmousedown = onListMouseDown;
    $("take").onclick = e => {
      if (e.detail === 0) $("batch").click();
      else toast("按住并拖到目标程序，或点「全部复制」");
    };
    syncBasket();
  }

  let folderSeq = 0;
  async function loadFolders() {
    const seq = ++folderSeq;
    try {
      const res = await apiGet("/api/folders", {root: state.root});
      if (seq !== folderSeq) return;
      const sel = $("folder");
      const cur = state.folder ? JSON.stringify([state.folderRoot,state.folder]) : "";
      sel.innerHTML = '<option value="">全部目录</option>';
      (res.items || []).forEach((f) => {
        const src = state.sources.find(s => s.root === f.root);
        if ((state.tool && src?.tool !== state.tool) || (state.project && src?.project !== state.project)) return;
        const o = document.createElement("option");
        o.value = JSON.stringify([f.root,f.folder]);
        o.textContent = (state.root ? "" : sourceTitle(f.root)+" / ") + f.label + " ("+f.count+")";
        sel.appendChild(o);
      });
      sel.value = cur;
      if (sel.value !== cur) sel.add(new Option("当前目录（无文件）",cur,true,true));
    } catch (e) { /* ignore */ }
  }

  async function loadStats() {
    try {
      const s = await apiGet("/api/stats");
      $("stat-total").textContent = `${s.total} 个文件 · 原件共 ${fmtSize(s.size)}`;
    } catch (e) { /* ignore */ }
  }

  async function load(reset) {
    const seq = ++state.loadSeq;
    const offset = reset ? 0 : state.items.length;
    try {
      const params = {
        compact: 1, fields: $("fields").value, tool: state.tool, project: state.project, root: state.folderRoot || state.root, pinned: state.onlyPin ? 1 : "", q: state.query, category: state.category, folder: state.folder,
        sort: state.sort, limit: state.limit, offset, show_all: state.showAll ? 1 : 0,
      };
      let res, pinRes = null;
      if (flatMode()) {
        res = await apiGet("/api/search", params);
      } else {
        // 默认视图：置顶分组与主列表分开取，置顶再多也不挤掉最新文件
        [res, pinRes] = await Promise.all([
          apiGet("/api/search", Object.assign({}, params, { pinned: 0 })),
          apiGet("/api/search", Object.assign({}, params, { pinned: 1, limit: state.pinnedOpen ? 60 : 1, offset: 0 })),
        ]);
      }
      if (seq !== state.loadSeq) return;
      state.total = res.total || 0;
      state.hasMore = !!res.has_more;
      state.hiddenCount = (res.hidden_count || 0) + (pinRes?.hidden_count || 0);
      state.items = reset ? (res.items || []) : state.items.concat(res.items || []);
      state.pinnedItems = pinRes ? (pinRes.items || []) : [];
      state.pinnedTotal = pinRes ? (pinRes.total || 0) : 0;
      const key = JSON.stringify({...params,offset:0});
      renderList();
      if (state.lastKey !== key) $("list").scrollTop = 0;
      state.lastKey = key;
      renderCounts();
      if (reset && state.selectedPath && !document.hidden && !$("view-main").hidden) {
        const current = findItem(state.selectedPath);
        if (!current || (!state.pinnedOpen && !flatMode() && current.pinned)) clearPreview();
        else if (state.previewStamp !== stamp(current)) selectItem(current);
      }
    } catch (e) {
      if (seq !== state.loadSeq) return;
      if (e.status === 401) { showAuthError(e.message); return; }
      $("result-count").textContent = "加载失败";
      setStatus(e.message || "加载失败", true);
    }
  }

  function renderCounts() {
    const totalAll = state.total + state.pinnedTotal;
    const parts = [`共 ${totalAll} 项`];
    if (state.query) parts.push(`“${state.query}”`);
    if (state.items.length < state.total || state.pinnedTotal > (state.pinnedOpen ? state.pinnedItems.length : 0)) parts.push(`已显示 ${state.items.length + (state.pinnedOpen ? state.pinnedItems.length : 0)}`);
    $("result-count").textContent = parts.join(" · ");
    const btn = $("btn-show-all");
    if (state.showAll) {
      btn.hidden = false;
      btn.className = "toggle-btn active";
      btn.textContent = "隐藏临时文件";
    } else if (state.hiddenCount > 0) {
      btn.hidden = false;
      btn.className = "toggle-btn";
      btn.textContent = `显示临时文件 (${state.hiddenCount})`;
    } else {
      btn.hidden = true;
    }
    $("list-more").hidden = !state.hasMore;
  }

  function flatMode() {
    return !!(state.onlyPin || state.query || state.category || state.folder || state.sort !== "mtime" || state.showAll);
  }

  function itemHTML(it, inPinned) {
    const cls = "item" + (state.selectedPath === it.path ? " selected" : "") + (inPinned ? " pinned-item" : "");
    return `<div class="${cls}" data-path="${esc(it.path)}" data-cat="${esc(it.category)}">
      <div class="item-icon" draggable="true" title="拖到中转区、预览区或置顶按钮" data-cat="${esc(it.category)}">${glyph(it.category)}</div>
      <div class="item-main">
        <div class="item-top">
          <span class="item-name" title="${esc(it.path)}">${esc(it.name)}</span>
          ${it.pinned ? '<span class="item-pin">★</span>' : ""}
          <span class="item-meta">${esc(fmtTime(it.mtime).replace("今天 ",""))}</span>
        </div>
        <div class="item-sub">
          <span class="suffix">${esc(extAbbr(it.ext))}</span><span class="src-badge" title="来源：${esc(sourceTitle(it.root))}">${esc(sourceTitle(it.root))}</span>
          <span class="item-rel" title="${esc(it.rel_path || it.name)}">${esc(it.rel_dir || "根目录")}</span>
          
        </div>
      </div><button class="icon-btn" data-add aria-pressed="${basket.has(it.path)}" title="${basket.has(it.path)?"从中转区移除":"加入中转区"}">${glyph(basket.has(it.path)?"check":"plus")}</button><button class="icon-btn" data-copy title="复制文件"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 9h11v12H9z M15 6V3H4v12h2"/></svg></button>
    </div>`;
  }

  function renderList() {
    tiles.disconnect();
    queued.clear();
    const list = $("list");
    const items = state.items;
    if (!state.sources.length) {
      list.innerHTML = `<div class="empty-state">
        <div class="big">◫</div>
        <div>还没有关联任何文件夹</div>
        <div class="hint">空投箱只读取你确认过的文件夹；点下面的按钮选择来源后才会扫描。</div>
        <button type="button" class="btn primary" id="empty-open-setup">选择要关注的文件夹</button>
      </div>`;
      const b = $("empty-open-setup");
      if (b) b.onclick = () => openSettings(true);
      return;
    }
    if (!items.length && !(state.pinnedItems.length && !flatMode())) {
      list.innerHTML = `<div class="empty-state">
        <div class="big">⌕</div>
        <div>${state.query || state.category || state.folder || state.onlyPin ? "没有找到匹配的内容" : "关联的文件夹里还没有可显示的文件"}</div>
        <div class="hint">${state.query ? "试试更短的关键词，或检查拼写（按字面包含匹配）" : "检查来源状态，或清除当前筛选条件"}</div>
      </div>`;
      return;
    }
    let html = "";
    if (!flatMode()) {
      const pinnedItems = state.pinnedItems;
      if (pinnedItems.length) {
        html += `<div class="pinned-head" data-pin-toggle="1" role="button" tabindex="0">
          <span class="caret">${state.pinnedOpen ? "▾" : "▸"}</span><span class="star">★</span>
          <span>置顶 ${state.pinnedTotal || pinnedItems.length} 项</span>
          <span class="hint">${state.pinnedOpen ? "折叠" : "展开"}${state.pinnedOpen && state.pinnedTotal>60 ? " · 前 60 项，点上方置顶查看全部" : ""}</span>
        </div>`;
        if (state.pinnedOpen) {
          const groups = new Map();
          for (const it of pinnedItems) {
            const key = JSON.stringify([it.root,it.rel_dir]);
            if (!groups.has(key)) groups.set(key, []);
            groups.get(key).push(it);
          }
          for (const group of groups.values()) {
            const first = group[0];
            html += '<div class="pin-group">' + esc(sourceTitle(first.root)) + ' / ' +
              esc(first.rel_dir || "根目录") + '</div>';
            html += group.map(it => itemHTML(it,true)).join("");
          }
        }
      }
      let day = "";
      for (const it of items) {
        const label = fmtTime(it.mtime).split(" ")[0];
        if (label !== day) html += '<div class="day">'+esc(label)+'</div>';
        day = label;
        html += itemHTML(it,false);
      }
    } else {
      html = items.map((it) => itemHTML(it, !!it.pinned)).join("");
    }
    list.innerHTML = html;
    watchTiles();
  }

  function findItem(path) {
    return state.items.find((i) => i.path === path) || state.pinnedItems.find((i) => i.path === path);
  }

  function clearPreview() {
    state.selectedPath = "";
    if (state.previewAbort) { try { state.previewAbort.abort(); } catch (e) { /* ignore */ } state.previewAbort = null; }
    state.previewSeq++;
    $("preview-empty").hidden = false;
    $("preview-body").hidden = true;
    $("preview-body").innerHTML = "";
    $("list").querySelector(".selected")?.scrollIntoView({block:"nearest"});
    document.querySelectorAll(".item.selected").forEach((n) => n.classList.remove("selected"));
  }

  // ---------------------------------------------------------------- 预览
  const stamp = it => JSON.stringify([it.root,it.size,it.mtime,sourceTitle(it.root)]);
  async function selectItem(it) {
    state.previewStamp = stamp(it);
    state.selectedPath = it.path;
    document.querySelectorAll(".item").forEach((n) => n.classList.toggle("selected", n.dataset.path === it.path));
    requestAnimationFrame(() => $("list").querySelector(".selected")?.scrollIntoView({block:"nearest"}));
    if (state.previewAbort) { try { state.previewAbort.abort(); } catch (e) { /* ignore */ } }
    const ctrl = new AbortController();
    state.previewAbort = ctrl;
    const seq = ++state.previewSeq;
    $("preview-empty").hidden = true;
    const body = $("preview-body");
    body.hidden = false;
    body.innerHTML = `<div class="empty-preview">读取中…</div>`;
    try {
      const r = await fetch("/api/preview?path=" + enc(it.path), {
        headers: { "X-Airbox-Session": TOKEN }, cache: "no-store", signal: ctrl.signal,
      });
      const data = await r.json();
      if (seq !== state.previewSeq) return;
      if (!r.ok || !data.ok) {
        body.innerHTML = `<div class="empty-preview">${esc(data.error || "预览失败")}</div>`;
        return;
      }
      renderPreview(it, data);
    } catch (e) {
      if (e && e.name === "AbortError") return;
      if (seq !== state.previewSeq) return;
      body.innerHTML = `<div class="empty-preview">预览失败：${esc(String(e.message || e))}</div>`;
    }
  }

  function renderPreview(it, data) {
    const src = sourceTitle(it.root);
    const rel = it.rel_dir || data.rel_dir || "根目录";
    const meta = `${src ? src + " · " : ""}${rel} · ${CATS[data.category] || "文件"} · ${fmtSize(data.size)} · ${fmtTime(data.mtime)}`;
    let content = "";
    let notice = "";
    const rawUrl = (data.thumbnail ? "/api/thumbnail?path=" : "/api/raw?path=") + enc(data.path);
    if (data.truncated) notice = "正文较长，仅显示开头部分";
    if (data.dimensions) notice = data.dimensions.join(" × ") + (data.thumbnail ? " · 缩略预览" : "");
    if (data.type === "text") {
      if (data.html) notice += " 静态预览 · 脚本和外部资源已关闭";
      content = `<div class="preview-scroll"><pre>${esc(data.content || "")}</pre></div>`;
    } else if (data.type === "image") {
      content = `<div class="preview-scroll"><div class="center-box"><img alt="${esc(data.name)}" src="${rawUrl}"></div></div>`;
    } else if (data.type === "pdf") {
      content = `<div class="preview-scroll pad-zero"><iframe title="PDF 预览" src="${rawUrl}"></iframe></div>`;
    } else if (data.type === "media") {
      const ext = (data.ext || "").toLowerCase();
      if (AUDIO_EXTS.has(ext)) {
        content = `<div class="preview-scroll center-box"><audio controls src="${rawUrl}"></audio></div>`;
      } else {
        content = `<div class="preview-scroll center-box"><video controls src="${rawUrl}"></video></div>`;
      }
    } else if (data.type === "blocked") {
      notice = data.message || "凭据类文件不展示正文";
      content = `<div class="preview-scroll"><div class="binary-box"><div class="big">🔒</div><div>${esc(notice)}</div></div></div>`;
      notice = "";
    } else {
      content = `<div class="preview-scroll"><div class="binary-box"><div class="big">▤</div><div>此类型不支持面板内预览</div><div class="hint">可以复制文件到其他程序打开，或直接定位到原目录</div></div></div>`;
    }
    if (data.risky) {
      notice = "脚本 / 可执行文件 / 快捷方式：双击与「打开」默认只定位，不直接运行";
    }
    const body = $("preview-body");
    body.innerHTML = `
      <div class="preview-head">
        <div class="preview-title" title="按住拖出文件" data-path="${esc(it.path)}">${esc(data.name)}</div>
        <div class="preview-meta">${esc(meta)}</div>
        <div class="preview-actions">
          <button type="button" class="btn primary small" id="p-copy-file" title="Ctrl+C">复制文件</button>
          <button type="button" class="btn small" id="p-copy-path" title="Ctrl+Shift+C">复制路径</button>
          <button type="button" class="btn small" id="p-open">${data.risky ? "安全定位" : "打开"}</button>
          <button type="button" class="btn ghost small" id="p-locate">定位</button>
        </div>
      </div>
      ${notice ? `<div class="preview-notice">${esc(notice)}</div>` : ""}
      ${content}`;
    if (data.html && data.type === "text") {
      const area = body.querySelector(".preview-scroll");
      const source = area.querySelector("pre");
      const preview = document.createElement("iframe");
      preview.title = "HTML 静态预览";
      preview.setAttribute("sandbox", "");
      preview.referrerPolicy = "no-referrer";
      const doc = document.createElement("template");
      doc.innerHTML = data.content || "";
      const allowed = new Set("style main article section aside div header footer nav h1 h2 h3 h4 h5 h6 p span b strong i em a pre code blockquote br hr img table thead tbody tfoot tr td th caption ul ol li dl dt dd figure figcaption small sup sub mark u s time address".split(" "));
      for (const el of doc.content.querySelectorAll("*")) {
        if (!allowed.has(el.localName) || el.namespaceURI !== "http://www.w3.org/1999/xhtml") { el.remove(); continue; }
        for (const attr of [...el.attributes]) {
          if (!/^(class|style|id|alt|width|height|colspan|rowspan|dir|lang)$/.test(attr.name) &&
              !(el.localName === "img" && attr.name === "src" && /^data:image\/(png|jpeg|gif|webp);base64,/i.test(attr.value))) el.removeAttribute(attr.name);
        }
      }
      preview.srcdoc = '<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src &#39;none&#39;; img-src data:; style-src &#39;unsafe-inline&#39;; base-uri &#39;none&#39;; form-action &#39;none&#39;"><style>body{overflow-wrap:anywhere;font:15px/1.7 system-ui;margin:16px}img{max-width:100%}</style>' + doc.innerHTML;
      source.hidden = true;
      area.append(preview);
      const mode = document.createElement("button");
      mode.className = "btn small";
      mode.textContent = "查看源码";
      mode.onclick = () => {
        source.hidden = !source.hidden;
        preview.hidden = !source.hidden;
        mode.textContent = source.hidden ? "查看源码" : "查看预览";
      };
      body.querySelector(".preview-actions").append(mode);
    }
    body.querySelector(".preview-title").onmousedown = onListMouseDown;
    const img = body.querySelector("img");
    if (img) img.onerror = () => img.replaceWith("图片过大或无法解码，请打开原件查看");
    $("p-copy-file").onclick = () => doCopyFile(data.path);
    $("p-copy-path").onclick = () => doCopyPath(data.path);
    $("p-open").onclick = () => doOpen(data.path);
    $("p-locate").onclick = () => doLocate(data.path);
  }

  async function doCopyFile(path) {
    try {
      const r = await apiPost("/api/copy_file", { path });
      toast(r.message || "已复制文件", "ok");
    } catch (e) { toast(e.message || "复制文件失败", "error"); }
  }
  async function doCopyPath(path) {
    try {
      await navigator.clipboard.writeText(path);
      toast("已复制路径", "ok");
    } catch (e) {
      const ta = document.createElement("textarea");
      ta.value = path; ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select();
      let ok = false;
      try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
      document.body.removeChild(ta);
      toast(ok ? "已复制路径" : "复制路径失败", ok ? "ok" : "error");
    }
  }
  async function doOpen(path) {
    try {
      const r = await apiPost("/api/open", { path });
      toast(r.message || "已打开", r.action === "located" ? "info" : "ok");
    } catch (e) { toast(e.message || "打开失败", "error"); }
  }
  async function doLocate(path) {
    try {
      const r = await apiPost("/api/locate", { path });
      toast(r.message || "已定位", "ok");
    } catch (e) { toast(e.message || "定位失败", "error"); }
  }

  // ---------------------------------------------------------------- 拖拽（原生桥接）
  function onListMouseDown(e) {
    if (e.button !== 0) return;
    const row = e.target.closest("[data-path]");
    const batch = e.currentTarget === $("take");
    if (!batch && (!row || e.target.closest("button, a, .item-icon"))) return;
    const payload = batch ? batchPayload() : {path:row.dataset.path};
    e.preventDefault();
    const stop = () => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", stop);
      window.removeEventListener("blur", stop);
    };
    const move = async ev => {
      if (!(ev.buttons & 1)) return stop();
      if (Math.hypot(e.clientX-ev.clientX,e.clientY-ev.clientY) < 6) return;
      stop();
      try {
        const r = await apiPost("/api/drag_start", {...payload, moved:true});
        if (r.dropped) toast("目标程序已接受复制", "ok");
        else toast(r.cancelled ? "已取消拖拽" : "未完成拖拽，可用 Ctrl+C 复制");
      } catch (err) { transferError(err,payload); }
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", stop);
    window.addEventListener("blur", stop);
  }

  // ---------------------------------------------------------------- 设置
  function toolLabel(t) {
    return ({ ...extraTools, codex:"Codex", doubao:"豆包", workbuddy: "WorkBuddy", zcode: "ZCode", claude: "Claude", downloads: "公共下载",
      legacy: "待确认", existing: "待确认", cursor:"Cursor", chatgpt:"ChatGPT", trae:"Trae", windsurf:"Windsurf", custom: "自定义", test: "测试" })[t] || t || "自定义";
  }
  function statusLabel(s) {
    return ({ ok: ["在线", "ok"], paused: ["已暂停", "paused"], offline: ["离线", "offline"],
      error: ["扫描失败", "error"] })[s] || [s || "未知", "offline"];
  }

  async function openSettings(redetect) {
    showView("view-settings");
    await refreshState();
    renderSettings();
    $("disk").textContent = "索引数据库  " + fmtSize(state.config.db_size);
    $("tray-only").checked = !!state.config.tray_only;
    $("hotkey").value = state.config.hotkey || "";
    $("index-interval").value = state.config.index_interval_sec || 60;
    const st = state.hotkeyStatus || {};
    $("hotkey-state").textContent = st.text || "";
    $("candidate-box").hidden = true;
    $("settings-tool").innerHTML = options("custom");
    document.querySelector(".settings-scroll").scrollTop = 0;
    if (redetect) await detectCandidates();
  }
  function backToMain() {
    enterMain();
  }

  function renderSettings() {
    const sl = $("sources-list");
    if (!state.sources.length && !state.pending.length) {
      sl.innerHTML = `<div class="hint">尚未关联任何文件夹。点下方「重新检测工具」或手动添加。</div>`;
    } else {
      sl.innerHTML = [...state.sources,...state.pending].map((s) => {
        const pending = state.pending.includes(s);
        const [slabel, scls] = pending ? ["待确认 · 未监听","paused"] : statusLabel(s.status);
        return `<div class="path-row">
          <div class="info">
            <div class="p">${esc(s.direct ? (s.tool==="qwen" && s.basis.includes("仅监听新增") ? "千问 · 默认目录新增文件" : toolLabel(s.tool)+" · 文件直收") : s.root)}</div>
            <div class="classify" ${s.direct?"hidden":""}>
              <select aria-label="工具">${options(pending ? "custom" : s.tool)}</select>
              <input type="text" maxlength="60" placeholder="项目名称（选填）" value="${esc(s.project)}" aria-label="项目名称">
              <button class="btn small" data-src-act="classify" data-root="${esc(s.root)}">${pending ? "确认关联" : "保存归属"}</button>
            </div>
            <div class="sub">
              <span class="tool-badge" data-tool="${esc(s.tool)}">${esc(toolLabel(s.tool))}</span>
              <span class="status-badge ${scls}">${esc(slabel)}</span>
              · ${s.file_count} 个文件 · 依据：${esc(s.basis || "手动添加")}${s.status_msg ? " · " + esc(s.status_msg) : ""}
            </div>
          </div>
          <div class="actions">
            <button type="button" class="btn ghost small" ${pending?"hidden":""} data-src-act="pause" data-root="${esc(s.root)}">${s.paused ? "恢复" : "暂停"}</button>
            <button type="button" class="x" title="移除来源（不删除原件）" data-src-act="remove" data-root="${esc(s.root)}">✕ 移除</button>
          </div>
        </div>`;
      }).join("");
    }
    const pl = $("pins-list");
    pl.innerHTML = state.pins.length ? state.pins.map((p) => `<div class="path-row">
        <div class="info"><div class="p">${esc(p.path)}</div></div>
        <div class="actions"><button type="button" class="x" data-pin-act="remove" data-path="${esc(p.path)}">✕ 移除</button></div>
      </div>`).join("") : `<div class="hint">尚未添加置顶文件夹</div>`;
  }

  async function detectCandidates() {
    const box = $("candidate-box");
    box.hidden = false;
    const wrap = $("settings-candidates");
    wrap.innerHTML = `<div class="hint">正在检测…</div>`;
    try {
      const available = await discoverLocal("settings");
      state.setupCandidates = available.map((c) => Object.assign({}, c, { checked: false }));
      countPicked();
      showChoices("settings");
    } catch (e) {
      wrap.innerHTML = `<div class="hint">检测失败：${esc(e.message)}</div>`;
    }
  }

  async function addPickedCandidates(prefix) {
    if (reviewOthers(prefix)) return;
    const picks = state.setupCandidates.filter((c) => c.checked);
    if (!picks.length) { toast("请先勾选候选文件夹", "error"); return; }
    let ok = 0, fail = 0;
    for (const c of picks) {
      try {
        const r = await apiPost("/api/sources/add", { path: c.path, name: c.name, tool: c.tool, basis: c.basis });
        if (r.ok) ok++; else fail++;
      } catch (e) { fail++; }
    }
    await refreshState();
    renderSettings();
    await Promise.all([loadFolders(), loadStats()]);
    await load(true);
    await detectCandidates();
    toast(fail ? `已添加 ${ok} 个，${fail} 个失败` : `已添加 ${ok} 个来源，正在扫描…`, fail ? "error" : "ok");
  }

  async function addSourcePath(path, tool, basis) {
    try {
      const r = await apiPost("/api/sources/add", { path, tool: tool || "custom", basis: basis || "手动添加" });
      if (r.duplicate) toast("该文件夹已经关联过");
      else toast("已添加来源，正在扫描…", "ok");
      await refreshState();
      renderSettings();
      await Promise.all([loadFolders(), loadStats()]);
      await load(true);
      return r.ok;
    } catch (e) { toast(e.message || "添加失败", "error"); return false; }
  }

  // ---------------------------------------------------------------- 事件绑定
  function bindEvents() {
    $("hotkey-badge").onclick = () => $("keys").showModal();
    $("keys-close").onclick = () => $("keys").close();
    bindBasket();
    bindWorkspace();
    renderCats();
    $("btn-hide").onclick = () => apiPost("/api/hide", {}).catch(() => {});
    $("btn-settings").onclick = () => openSettings(false);
    $("btn-back").onclick = backToMain;

    // 搜索
    let composing = false, searchTimer = null;
    const qEl = $("q");
    const applySearch = () => {
      state.query = qEl.value.trim();
      $("btn-clear").hidden = !qEl.value;
      load(true);
    };
    qEl.addEventListener("keydown", e => {
      if (composing || e.isComposing || !["ArrowDown","Enter"].includes(e.key)) return;
      e.preventDefault();
      clearTimeout(searchTimer);
      const enterResult = () => {
        if (qEl.value.trim() !== state.query) return;
        const row = $("list").querySelector(".item");
        if (row) row.click();
      };
      state.query = qEl.value.trim();
      load(true).then(enterResult);
    });
    qEl.addEventListener("compositionstart", () => { composing = true; });
    qEl.addEventListener("compositionend", () => {
      composing = false; clearTimeout(searchTimer);
      searchTimer = setTimeout(applySearch, 30);
    });
    qEl.addEventListener("input", (e) => {
      if (composing || e.isComposing) return;
      $("btn-clear").hidden = !qEl.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(applySearch, 180);
    });
    $("btn-clear").onclick = () => {
      qEl.value = ""; state.query = ""; $("btn-clear").hidden = true; load(true); qEl.focus();
    };
    $("folder").onchange = (e) => { [state.folderRoot,state.folder] = JSON.parse(e.target.value || '["",""]'); load(true); };
    $("sort").onchange = (e) => { state.sort = e.target.value; load(true); };
    $("btn-show-all").onclick = () => { state.showAll = !state.showAll; load(true); };
    $("btn-more").onclick = () => load(false);

    // 列表事件
    $("manage").innerHTML = glyph("folder")+"管理文件夹";
    $("manage").onclick = () => openSettings(false);
    $("rail-toggle").onclick = () => $("view-main").classList.toggle(innerWidth < 900 ? "show-rail" : "no-rail");
    $("only-pin").onclick = e => {
      state.onlyPin = !state.onlyPin;
      e.currentTarget.classList.toggle("active", state.onlyPin);
      load(true);
    };
    const listEl = $("list");
    const pane = document.querySelector(".preview-pane");
    let dragging = null;
    listEl.addEventListener("dragstart", e => {
      if (!e.target.matches(".item-icon")) return;
      dragging = findItem(e.target.closest(".item").dataset.path);
      if (!dragging) return;
      e.dataTransfer.setData("application/x-airbox-item", "1");
      e.dataTransfer.effectAllowed = "copy";
      $("only-pin").textContent = "置顶所在目录";
      $("view-main").classList.add("dragging");
    });
    const finishDrag = () => {
      dragging = null;
      $("only-pin").textContent = "置顶";
      $("view-main").classList.remove("dragging");
    };
    window.addEventListener("dragend", finishDrag);
    for (const zone of [pane, $("only-pin"), $("basket")]) {
      zone.addEventListener("dragover", e => {
        if (!dragging) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = "copy";
      });
      zone.addEventListener("drop", async e => {
        if (!dragging) return;
        e.preventDefault();
        const it = dragging;
        finishDrag();
        if (zone === pane) return selectItem(it);
        if (zone === $("basket")) return collect(it);
        try {
          const path = it.path.slice(0, -it.name.length);
          await apiPost("/api/pins/add", {path});
          toast("已置顶所在目录，可在设置中移除", "ok");
          scheduleRefresh();
        } catch (err) { toast(err.message, "error"); }
      });
    }
    listEl.addEventListener("click", (e) => {
      const pt = e.target.closest("[data-pin-toggle]");
      if (pt) {
        state.pinnedOpen = !state.pinnedOpen;
        localStorage.setItem("airbox_pinned_open", state.pinnedOpen ? "1" : "0");
        load(true);
        return;
      }
      const row = e.target.closest(".item");
      if (!row) return;
      const it = findItem(row.dataset.path);
      if (!it) return;
      if (e.target.closest("[data-add]")) {
        if (basket.delete(it.path)) syncBasket(); else collect(it);
        return;
      }
      if (e.target.closest("[data-copy]")) return doCopyFile(it.path);
      listEl.focus({ preventScroll: true });
      selectItem(it);
    });
    listEl.addEventListener("dblclick", (e) => {
      if (e.target.closest("button")) return;
      const row = e.target.closest(".item");
      if (!row) return;
      const it = findItem(row.dataset.path);
      if (it) doOpen(it.path);
    });
    listEl.addEventListener("mousedown", onListMouseDown);
    listEl.addEventListener("keydown", (e) => {
      if (e.target.matches("[data-pin-toggle]") && ["Enter"," "].includes(e.key)) {
        e.preventDefault(); e.target.click(); return;
      }
      if (["ArrowDown","ArrowUp"].includes(e.key) || (grid && ["ArrowLeft","ArrowRight"].includes(e.key))) {
        e.preventDefault();
        const rows = [...listEl.querySelectorAll(".item")];
        const i = rows.findIndex(row => row.dataset.path === state.selectedPath);
        const step = grid && ["ArrowDown","ArrowUp"].includes(e.key) ?
          getComputedStyle(listEl).gridTemplateColumns.split(" ").length : 1;
        const delta = ["ArrowDown","ArrowRight"].includes(e.key) ? step : -step;
        const row = rows[i < 0 ? 0 : Math.max(0,Math.min(rows.length-1,i+delta))];
        if (row) { row.scrollIntoView({block:"nearest"}); selectItem(findItem(row.dataset.path)); }
        return;
      }
      if (!state.selectedPath || e.target.closest("button")) return;
      if (e.code === "Space" && !e.ctrlKey && !e.shiftKey && !e.altKey) {
        e.preventDefault();
        if (e.repeat) return;
        const it = findItem(state.selectedPath);
        if (it) { if (basket.delete(it.path)) syncBasket(); else collect(it); }
        return;
      }
      if (e.key === "Enter") { e.preventDefault(); doOpen(state.selectedPath); return; }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "c") {
        e.preventDefault();
        if (e.shiftKey) doCopyPath(state.selectedPath); else doCopyFile(state.selectedPath);
      }
    });

    // 全局键盘
    document.addEventListener("keydown", (e) => {
      if (e.isComposing || composing) return;
      if (e.key === "F1") {
        e.preventDefault();
        if (!e.repeat) $("keys").open ? $("keys").close() : $("keys").showModal();
        return;
      }
      if ($("keys").open) return;
      const key = e.key.toLowerCase();
      if ((e.ctrlKey || e.metaKey) && key === "k") {
        e.preventDefault();
        if (!$("view-main").hidden) { qEl.focus(); qEl.select(); }
        return;
      }
      if (e.key === "Escape" && !e.repeat) {
        e.preventDefault();
        if (!$("view-settings").hidden) { backToMain(); return; }
        apiPost("/api/hide", {}).catch(() => {});
      }
    });

    for (const id of ["setup-candidates","settings-candidates"]) {
      $(id).addEventListener("change", e => {
        if (!e.target.matches("[data-choose]")) return;
        const c = state.setupCandidates[Number(e.target.dataset.choose)];
        c.touched = true;
        c.tool = e.target.value;
        c.name = c.path.split(/[\\/]/).filter(Boolean).pop() || c.name;
        c.basis = "手动指定工具";
        const row = e.target.closest(".candidate-row");
        row.querySelector(".assign-folder")?.remove();
        row.querySelector(".candidate-name").textContent = c.name;
        row.querySelector(".candidate-basis").textContent = "依据："+c.basis;
        countPicked();
      });
    }
    // 首次设置
    $("setup-candidates").addEventListener("change", (e) => {
      const cb = e.target.closest("input[data-cand]");
      if (!cb) return;
      const idx = Number(cb.dataset.idx);
      if (state.setupCandidates[idx]) Object.assign(state.setupCandidates[idx],{checked:cb.checked,touched:true});
      if (cb.checked) cb.closest(".candidate-row").querySelector(".assign-folder")?.remove();
      countPicked();
    });
    $("setup-add-custom").onclick = () => addCustomTo("setup", "setup-custom-path", state.setupCandidates, renderSetupCandidates);
    $("setup-pick").onclick = async () => {
      try {
        const r = await apiPost("/api/pick_folder", {});
        if (r.ok && r.path) {
          $("setup-custom-path").value = r.path;
          $("setup-add-custom").click();
        }
      } catch (e) { toast(e.message || "无法打开选择框", "error"); }
    };
    $("setup-start").onclick = setupStart;
    $("setup-skip").onclick = async () => {
      try { await apiPost("/api/config", { setup_done: true, source_reviewed: true }); } catch (e) { /* ignore */ }
      await enterMain();
    };

    // 设置页：来源操作（事件委托）
    $("sources-list").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-src-act]");
      if (!btn) return;
      const root = btn.dataset.root, act = btn.dataset.srcAct;
      try {
        if (act === "classify") {
          const box = btn.closest(".classify");
          await apiPost("/api/sources/classify", {root,tool:box.querySelector("select").value,project:box.querySelector("input").value.trim()});
          toast("已保存目录归属","ok");
        } else if (act === "remove") {
          const r = await apiPost("/api/sources/remove", { root });
          let msg = "已移除来源，原件未改动";
          if (r.cleared_files) msg = `已移除最后一个来源，清空 ${r.cleared_files} 条派生索引（原件未改动）`;
          else if (r.reassigned) msg = `已移除来源，${r.reassigned} 个重叠文件仍由其他来源覆盖`;
          toast(msg, "ok");
        } else if (act === "pause") {
          const src = state.sources.find((s) => s.root === root);
          await apiPost("/api/sources/pause", { root, paused: !(src && src.paused) });
          toast(src && src.paused ? "已恢复该来源" : "已暂停该来源的监听与扫描", "ok");
        }
        await refreshState();
        renderSettings();
        if (!state.sources.length) clearPreview();
        await Promise.all([loadFolders(), loadStats()]);
        await load(true);
      } catch (err) { toast(err.message || "操作失败", "error"); }
    });
    $("pins-list").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-pin-act]");
      if (!btn) return;
      try {
        await apiPost("/api/pins/remove", { path: btn.dataset.path });
        await refreshState(); renderSettings(); await load(true);
        toast("已取消置顶");
      } catch (err) { toast(err.message || "操作失败", "error"); }
    });
    $("btn-redetect").onclick = detectCandidates;
    $("btn-close-candidates").onclick = () => { $("candidate-box").hidden = true; };
    $("settings-candidates").addEventListener("change", (e) => {
      if (e.target.checked) e.target.closest(".candidate-row").querySelector(".assign-folder")?.remove();
      const cb = e.target.closest("input[data-cand]");
      if (!cb) return;
      const idx = Number(cb.dataset.idx);
      if (state.setupCandidates[idx]) Object.assign(state.setupCandidates[idx],{checked:cb.checked,touched:true});
      countPicked();
    });
    $("btn-add-candidates").onclick = () => addPickedCandidates("settings");
    $("btn-add-root").onclick = async () => {
      const v = $("new-root").value.trim();
      if (!v) return;
      if (await addSourcePath(v, $("settings-tool").value, "手动添加")) $("new-root").value = "";
    };
    $("btn-pick-root").onclick = async () => {
      try { const r = await apiPost("/api/pick_folder", {}); if (r.ok && r.path) $("new-root").value = r.path; }
      catch (err) { toast(err.message || "无法打开选择框", "error"); }
    };
    $("btn-add-pin").onclick = async () => {
      const v = $("new-pin").value.trim();
      if (!v) return;
      try {
        await apiPost("/api/pins/add", { path: v });
        $("new-pin").value = "";
        await refreshState(); renderSettings(); await load(true);
        toast("已添加置顶文件夹", "ok");
      } catch (err) { toast(err.message || "添加失败", "error"); }
    };
    $("btn-pick-pin").onclick = async () => {
      try { const r = await apiPost("/api/pick_folder", {}); if (r.ok && r.path) $("new-pin").value = r.path; }
      catch (err) { toast(err.message || "无法打开选择框", "error"); }
    };
    $("btn-save-settings").onclick = async () => {
      try {
        const r = await apiPost("/api/config", {
          tray_only: $("tray-only").checked, hotkey: $("hotkey").value.trim(), index_interval_sec: parseInt($("index-interval").value, 10) || 60,
        });
        state.config = r.config; state.hotkeyStatus = r.hotkey_status || state.hotkeyStatus;
        renderHotkeyBadge();
        $("hotkey-state").textContent = (state.hotkeyStatus && state.hotkeyStatus.text) || "已保存";
        toast("设置已保存" + (r.hotkey_status && r.hotkey_status.ok ? "" : "（热键冲突，请用托盘打开）"), r.hotkey_status && r.hotkey_status.ok ? "ok" : "error");
      } catch (err) { toast(err.message || "保存失败", "error"); }
    };
    $("btn-reindex").onclick = async () => {
      try { await apiPost("/api/reindex", { rebuild: false }); toast("已开始增量索引…"); }
      catch (err) { toast(err.message || "操作失败", "error"); }
    };
    $("btn-rebuild").onclick = async () => {
      try { await apiPost("/api/reindex", { rebuild: true }); toast("已清空派生索引并开始重建（来源与置顶保留）…"); }
      catch (err) { toast(err.message || "操作失败", "error"); }
    };

    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        clearPreview(); finishDrag(); dropTiles();
      }
      else if (!$("view-main").hidden) { renderList(); scheduleRefresh(); }
    });
    window.addEventListener("beforeunload", () => { if (state.previewAbort) { try { state.previewAbort.abort(); } catch (e) { /* ignore */ } } });
  }

  // ---------------------------------------------------------------- 版本轮询（服务端长轮询）
  let refreshTimer = null;
  function scheduleRefresh() {
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(async () => {
      if (document.hidden || $("view-main").hidden) return;
      if ($("view-main").classList.contains("dragging")) return scheduleRefresh();
      try {
        await refreshState();
        await Promise.all([loadFolders(), loadStats(), load(true)]);
      } catch (e) { /* ignore */ }
    }, 100);
  }
  let offerVersion = 0;
  async function receiveOffers() {
    const batch = await apiGet("/api/offers");
    if (batch.items.length) {
      if (!$("view-main").hidden) await openSettings(true);
      else if (!$("view-settings").hidden && $("candidate-box").hidden) await detectCandidates();
      const prefix = $("view-setup").hidden ? "settings" : "setup";
      for (const item of batch.items) {
        const existing = state.setupCandidates.find(c=>folderKey(c.path)===folderKey(item.path));
        if (!existing) state.setupCandidates.unshift({...item,checked:true});
        else if (!existing.checked && !existing.pending && !existing.touched) {
          Object.assign(existing,item,{checked:true});
        }
      }
      $(prefix+"-all").click();
      $(prefix+"-why").textContent = "已收到 AI 助手的目录建议，请核对归属和勾选项。确认前不会索引。";
      $(prefix+"-scope").scrollIntoView({block:"nearest"});
      await apiPost("/api/offers/dismiss",{paths:batch.items.map(c=>c.path)});
    }
    offerVersion = batch.version;
  }

  async function waitLoop() {
    while (true) {
      if (document.hidden) {
        await new Promise(resolve => document.addEventListener("visibilitychange", resolve, {once:true}));
        continue;
      }
      try {
        const r = await apiGet("/api/wait", { rev: state.revision, offers: offerVersion, timeout: 15 });
        if (r.offers && r.offers !== offerVersion) await receiveOffers();
        if (typeof r.revision === "number" && r.revision !== state.revision) {
          state.revision = r.revision;
          if (!$("view-setup").hidden) {
            const prev = state.sources.some(s=>s.direct);
            await refreshState();
            if (!prev && state.sources.some(s=>s.direct)) await enterMain(true);
          }
          scheduleRefresh();
        }
      } catch (e) {
        if (e.status === 401) { await sleep(3000); } else { await sleep(1200); }
      }
    }
  }

  function showAuthError(msg) {
    $("list").innerHTML = `<div class="empty-state"><div class="big">🔒</div><div>${esc(msg || "未授权")}</div>
      <div class="hint">请从系统托盘图标或全局热键重新打开空投箱面板。</div></div>`;
    $("result-count").textContent = "未连接";
    setStatus("未授权：请通过托盘或全局热键打开空投箱", true);
  }

  // ---------------------------------------------------------------- 启动
  async function boot() {
    bindEvents();
    try {
      const st = await refreshState();
      if ((st.review && !state.sources.some(s=>s.direct)) || (!st.config.setup_done && state.sources.length === 0)) {
        await showSetup();
      } else {
        await enterMain(true);
      }
      if (st.offers) await receiveOffers().catch(()=>{});
      waitLoop();
    } catch (e) {
      if (e.status === 401) {
        showView("view-main");
        showAuthError(e.message);
      } else {
        setStatus("初始化失败：" + (e.message || e), true);
      }
    }
  }

  boot();
})();



/* ==========================================================================
   樱町制服馆智能购物助手 · 前端交互核心逻辑
   功能：SSE 实时流式对话、Antigravity 折叠式检索轨迹、可点击商品编号芯片、
         多会话本地持久化、实时商品目录筛选与尺码快速匹配
   ========================================================================== */

(() => {
  "use strict";

  const STORAGE_KEYS = {
    CONVERSATIONS: "sakura_jk_conversations_v1",
    SETTINGS: "sakura_jk_settings_v1",
    THEME: "sakura_jk_theme_v1",
  };

  const SOURCE_LABELS = {
    suggestions: "搭配建议",
    after_sales: "售后说明",
    product_notes: "商品注意",
    products: "商品目录",
  };

  // 后端基址：页面由 webui.py 在 5001 提供时，API 在 5000；
  // 若页面直接由 app.py 在 5000 提供，则使用同源地址。
  const API_BASE = window.location.port === "5001" ? "http://127.0.0.1:5000" : "";

  // 工具名 → 中文展示名，便于用户理解轨迹卡片
  const TOOL_LABELS = {
    search_products: "商品检索",
    get_product_detail: "商品详情",
    search_knowledge: "知识检索",
    check_size: "尺码推荐",
    calc_total_price: "合计金额",
  };

  // 执行阶段中文名：与后端 executor 的 stages.name 一一对应
  const STAGE_LABELS = {
    permission: "权限",
    validate: "校验",
    cache: "幂等",
    execute: "执行",
  };

  const state = {
    conversations: [],
    activeId: null,
    products: [],
    guide: null,
    knowledgeDocs: [],
    status: null,
    catalogFilter: "all",
    catalogQuery: "",
    staticMode: false,
    isStreaming: false,
    abortController: null,
    settings: {
      useRag: true,
      useHistory: true,
    },
  };

  // DOM 缓存
  const el = {
    appShell: document.getElementById("appShell"),
    drawerBackdrop: document.getElementById("drawerBackdrop"),
    brandHome: document.getElementById("brandHome"),
    collapseSidebarBtn: document.getElementById("collapseSidebarBtn"),
    expandSidebarBtn: document.getElementById("expandSidebarBtn"),
    newChatBtn: document.getElementById("newChatBtn"),
    openCatalogQuickBtn: document.getElementById("openCatalogQuickBtn"),
    openGuideQuickBtn: document.getElementById("openGuideQuickBtn"),
    openArchQuickBtn: document.getElementById("openArchQuickBtn"),
    sidebarProductCount: document.getElementById("sidebarProductCount"),
    conversationList: document.getElementById("conversationList"),
    backendStatusPill: document.getElementById("backendStatusPill"),
    statusDot: document.getElementById("statusDot"),
    statusText: document.getElementById("statusText"),
    themeToggleBtn: document.getElementById("themeToggleBtn"),
    openSettingsBtn: document.getElementById("openSettingsBtn"),

    currentChatTitle: document.getElementById("currentChatTitle"),
    modelBadgeText: document.getElementById("modelBadgeText"),
    toggleRightPaneBtn: document.getElementById("toggleRightPaneBtn"),

    chatScroll: document.getElementById("chatScroll"),
    welcomeView: document.getElementById("welcomeView"),
    suggestionGrid: document.getElementById("suggestionGrid"),
    messageList: document.getElementById("messageList"),

    chatInput: document.getElementById("chatInput"),
    sendBtn: document.getElementById("sendBtn"),
    ragToggleChip: document.getElementById("ragToggleChip"),
    composerCatalogChip: document.getElementById("composerCatalogChip"),
    composerSizeChip: document.getElementById("composerSizeChip"),

    rightPane: document.getElementById("rightPane"),
    closeRightPaneBtn: document.getElementById("closeRightPaneBtn"),
    paneTabs: document.querySelectorAll(".pane-tab"),
    tabCatalog: document.getElementById("tabCatalog"),
    tabGuide: document.getElementById("tabGuide"),
    tabArchitecture: document.getElementById("tabArchitecture"),
    tabReport: document.getElementById("tabReport"),
    reportTotal: document.getElementById("reportTotal"),
    reportPassed: document.getElementById("reportPassed"),
    reportFailed: document.getElementById("reportFailed"),
    reportRate: document.getElementById("reportRate"),
    reportMeta: document.getElementById("reportMeta"),
    reportCaseList: document.getElementById("reportCaseList"),
    refreshReportBtn: document.getElementById("refreshReportBtn"),

    catalogSearch: document.getElementById("catalogSearch"),
    catalogFilters: document.getElementById("catalogFilters"),
    productCardList: document.getElementById("productCardList"),

    calcWaist: document.getElementById("calcWaist"),
    calcHeight: document.getElementById("calcHeight"),
    calcWeight: document.getElementById("calcWeight"),
    calcResult: document.getElementById("calcResult"),
    skirtSizeTable: document.querySelector("#skirtSizeTable tbody"),
    topSizeTable: document.querySelector("#topSizeTable tbody"),
    craftNoteBox: document.getElementById("craftNoteBox"),
    knowledgeSummaryList: document.getElementById("knowledgeSummaryList"),

    priorityStack: document.getElementById("priorityStack"),
    archModeBadge: document.getElementById("archModeBadge"),
    telemetryGrid: document.getElementById("telemetryGrid"),

    settingsModal: document.getElementById("settingsModal"),
    closeSettingsBtn: document.getElementById("closeSettingsBtn"),
    cancelSettingsBtn: document.getElementById("cancelSettingsBtn"),
    saveSettingsBtn: document.getElementById("saveSettingsBtn"),
    clearAllChatsBtn: document.getElementById("clearAllChatsBtn"),
    settingUseHistory: document.getElementById("settingUseHistory"),
    settingUseRag: document.getElementById("settingUseRag"),

    productModal: document.getElementById("productModal"),
    closeProductModalBtn: document.getElementById("closeProductModalBtn"),
    productModalId: document.getElementById("productModalId"),
    productModalTitle: document.getElementById("productModalTitle"),
    productModalImg: document.getElementById("productModalImg"),
    productModalType: document.getElementById("productModalType"),
    productModalPrice: document.getElementById("productModalPrice"),
    productModalDesign: document.getElementById("productModalDesign"),
    productModalSpecs: document.getElementById("productModalSpecs"),
    productModalTags: document.getElementById("productModalTags"),
    productModalOutfitBtn: document.getElementById("productModalOutfitBtn"),
    productModalAskBtn: document.getElementById("productModalAskBtn"),

    toast: document.getElementById("toast"),
  };

  // =========================================================================
  // 工具函数
  // =========================================================================

  function uid() {
    return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
  }

  // 转义 HTML 特殊字符，防止消息或商品文案注入 DOM
  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  let toastTimer = null;
  // 显示底部轻量提示条并在超时后自动隐藏
  function showToast(message) {
    el.toast.textContent = message;
    el.toast.classList.add("visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.toast.classList.remove("visible");
    }, 2200);
  }

  // 将商品颜色描述映射为色卡预览使用的十六进制色值
  function colorToSwatchHex(colorText) {
    const s = String(colorText || "");
    if (s.includes("藏青")) return "#1e3a5f";
    if (s.includes("雾霾蓝")) return "#7c99b4";
    if (s.includes("灰蓝")) return "#647f9e";
    if (s.includes("浅粉") || s.includes("樱花")) return "#f5b8cb";
    if (s.includes("奶白")) return "#f4efe6";
    if (s.includes("黑")) return "#22252b";
    return "#6366f1";
  }

  // 根据商品编号拼装本地静态商品图片路径
  function getProductImageUrl(productId) {
    return `/images/${encodeURIComponent(productId)}.jpg`;
  }

  // 后端接口不可用（纯静态服务器）时，直接使用 /images/ 下的静态图片渲染目录
  const STATIC_PRODUCTS = [
    { product_id: "JK001", name: "星野蓝白水手服", product_type: "水手服上衣", color: "藏青白色混搭", material: "聚酯纤维混纺", sizes: "XS、S、M、L", price: 128.0 },
    { product_id: "JK002", name: "樱雪粉白水手服", product_type: "水手服上衣", color: "浅粉白色混搭", material: "聚酯纤维混纺", sizes: "XS、S、M、L", price: 138.0 },
    { product_id: "JK003", name: "月影黑白关东襟", product_type: "关东襟水手服上衣", color: "黑色、白色", material: "棉涤混纺", sizes: "XS、S、M、L", price: 148.0 },
    { product_id: "JK004", name: "雪町藏青礼幌襟", product_type: "札幌襟水手服上衣", color: "藏青白混搭", material: "聚酯纤维", sizes: "XS、S、M、L", price: 158.0 },
    { product_id: "JK005", name: "森系奶白针织开衫", product_type: "针织开衫", color: "奶白色", material: "针织混纺", sizes: "XS、S、M、L", price: 119.0 },
    { product_id: "JK006", name: "经典藏青百褶裙", product_type: "纯色百褶裙", color: "藏青色", material: "聚酯纤维", sizes: "XS、S、M、L", price: 99.0 },
    { product_id: "JK007", name: "格纹灰蓝百褶裙", product_type: "格纹百褶裙", color: "灰蓝格纹", material: "聚酯纤维", sizes: "XS、S、M、L", price: 109.0 },
    { product_id: "JK008", name: "樱花粉格纹百褶裙", product_type: "格纹百褶裙", color: "浅粉色、白色", material: "聚酯纤维", sizes: "XS、S、M、L", price: 119.0 },
    { product_id: "JK009", name: "黑曜石黑色百褶裙", product_type: "纯色百褶裙", color: "黑色", material: "聚酯纤维", sizes: "XS、S、M、L", price: 105.0 },
    { product_id: "JK010", name: "雾霭蓝格纹百褶裙", product_type: "格纹百褶裙", color: "雾霭蓝、灰色", material: "聚酯纤维", sizes: "XS、S、M、L", price: 115.0 },
  ];

  // 格式化商品价格（保留一位小数并去掉多余的 .0）
  function formatPrice(value) {
    const num = Number(value);
    if (!Number.isFinite(num)) return escapeHtml(String(value ?? ""));
    return num.toFixed(1).replace(/\.0$/, "");
  }

  // 纯静态降级模式下，使用前端内置商品清单渲染右侧目录
  function renderStaticCatalog() {
    const q = state.catalogQuery.trim().toLowerCase();
    const filter = state.catalogFilter;

    const filtered = STATIC_PRODUCTS.filter((p) => {
      if (filter !== "all" && !p.product_type.includes(filter)) return false;
      if (!q) return true;
      const hay = `${p.product_id} ${p.name} ${p.product_type} ${p.color} ${p.material} ${p.price}`.toLowerCase();
      return hay.includes(q);
    });

    el.sidebarProductCount.textContent = String(STATIC_PRODUCTS.length);

    if (filtered.length === 0) {
      el.productCardList.innerHTML = '<div class="empty-placeholder">未找到符合条件的商品</div>';
      return;
    }

    el.productCardList.innerHTML = filtered
      .map((p) => {
        const url = getProductImageUrl(p.product_id);
        const swatch = colorToSwatchHex(p.color);
        return `
          <article class="product-card" data-card-id="${escapeHtml(p.product_id)}">
            <div class="product-card-main">
              <a class="product-thumb-btn" href="${url}" target="_blank" rel="noopener" title="查看大图" style="display:block">
                <img src="${url}" alt="${escapeHtml(p.name)}" loading="lazy" />
                <span class="product-thumb-zoom" aria-hidden="true">
                  <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">
                    <circle cx="7" cy="7" r="4.2" />
                    <path d="m10.5 10.5 3 3" />
                  </svg>
                </span>
              </a>
              <div class="product-card-info">
                <div class="product-card-top">
                  <div class="product-id-line">
                    <span class="product-id-badge">${escapeHtml(p.product_id)}</span>
                    <span class="product-type-tag">${escapeHtml(p.product_type)}</span>
                  </div>
                  <span class="product-price">¥${formatPrice(p.price)}</span>
                </div>
                <h4 class="product-name">${escapeHtml(p.name)}</h4>
                <div class="product-meta-row">
                  <span class="meta-pill">
                    <span class="color-swatch" style="background:${swatch}"></span>
                    ${escapeHtml(p.color)}
                  </span>
                  <span class="meta-pill">${escapeHtml(p.material || "")}</span>
                </div>
              </div>
            </div>
          </article>
        `;
      })
      .join("");
  }

  // 从助手回复正文中提取提到的商品编号（如 JK001）并去重
  function detectMentionedProducts(text) {
    const raw = String(text || "");
    if (!raw || !state.products.length) return [];
    const upper = raw.toUpperCase();
    const seen = new Set();
    const found = [];
    for (const p of state.products) {
      const pid = String(p.product_id || "");
      const pname = String(p.name || "");
      if ((pid && upper.includes(pid.toUpperCase())) || (pname && raw.includes(pname))) {
        if (!seen.has(pid)) {
          seen.add(pid);
          found.push(p);
        }
      }
    }
    return found;
  }

  // 为回复中提及的商品生成可点击的关联商品卡片 HTML
  function buildMentionedProductsHtml(text, streaming) {
    if (streaming) return "";
    const mentioned = detectMentionedProducts(text);
    if (!mentioned.length) return "";
    return `
      <div class="mentioned-products-strip">
        ${mentioned
          .map(
            (p) => `
          <button type="button" class="mentioned-product-card" data-preview-id="${escapeHtml(p.product_id)}" title="点击查看大图与详情">
            <img class="mentioned-product-thumb" src="${getProductImageUrl(p.product_id)}" alt="${escapeHtml(p.name)}" loading="lazy" />
            <span class="mentioned-product-meta">
              <span class="mentioned-product-name">${escapeHtml(p.name)}</span>
              <span class="mentioned-product-sub">
                <span>${escapeHtml(p.product_id)}</span>
                <strong>¥${formatPrice(p.price)}</strong>
              </span>
            </span>
          </button>
        `
          )
          .join("")}
      </div>
    `;
  }

  let activeModalProductId = null;

  // 打开指定商品的详情弹窗，展示大图、价格、面料与可选尺码
  function openProductModal(productId) {
    const p = state.products.find((item) => item.product_id === productId);
    if (!p) return;
    activeModalProductId = p.product_id;
    el.productModalId.textContent = p.product_id;
    el.productModalTitle.textContent = p.name;
    el.productModalImg.src = getProductImageUrl(p.product_id);
    el.productModalImg.alt = p.name;
    el.productModalType.textContent = p.product_type || "JK 制服";
    el.productModalPrice.textContent = `¥${formatPrice(p.price)}`;
    el.productModalDesign.textContent = p.design || "";

    const swatch = colorToSwatchHex(p.color);
    el.productModalSpecs.innerHTML = `
      <div class="spec-box">
        <div class="spec-label">配色</div>
        <div class="spec-val"><span class="color-swatch" style="display:inline-block;vertical-align:-1px;margin-right:5px;background:${swatch}"></span>${escapeHtml(p.color)}</div>
      </div>
      <div class="spec-box">
        <div class="spec-label">面料材质</div>
        <div class="spec-val">${escapeHtml(p.material)}</div>
      </div>
      <div class="spec-box" style="grid-column: span 2;">
        <div class="spec-label">可选尺码</div>
        <div class="spec-val">${escapeHtml(p.sizes)}</div>
      </div>
    `;

    el.productModalTags.innerHTML = (p.style_tags || [])
      .map((t) => `<span class="style-chip">${escapeHtml(t)}</span>`)
      .join("");

    el.productModal.hidden = false;
  }

  // 关闭商品详情弹窗并清空当前选中商品 ID
  function closeProductModal() {
    el.productModal.hidden = true;
    activeModalProductId = null;
  }

  // 将毫秒耗时格式化为 ms 或秒（如 1.25s）
  function formatDuration(ms) {
    if (!ms && ms !== 0) return "";
    return ms >= 1000 ? `${(ms / 1000).toFixed(2)}s` : `${ms}ms`;
  }

  // 将纯文本安全格式化，并把 JK001~JK010 渲染为可点击商品引用芯片
  function renderAssistantTextHtml(text, isStreaming) {
    // 真实模型可能输出 <span style="color:blue">JK001</span> 之类 HTML，
    // 也可能在工具轮数耗尽时泄露 <|DSML|...> 内部标记。
    // 先截断到协议标记之前，再清理普通 HTML，只保留自然语言。
    let clean = String(text || "");
    const protocolMatch = clean.search(/[<＜]\s*[|｜](?:\s*[|｜])?\s*(?:DSML|tool)/i);
    const hadProtocol = protocolMatch >= 0;
    if (hadProtocol) {
      clean = clean.slice(0, protocolMatch);
    }
    clean = clean
      .replace(/<br\s*\/?>/gi, "\n")
      .replace(/<\/?\s*[|｜][^>]*>/g, "")
      .replace(/<\/?[a-zA-Z][\s\S]*?>/g, "")
      .replace(/&nbsp;/gi, " ")
      .trim();
    // 如果整段都是协议标记、没有留下有效文字，给用户一个可读兜底
    if (hadProtocol && (!clean || /^[\d\s.,，。;；:：\-]+$/.test(clean))) {
      clean = "抱歉，本次查询没有返回可用结果，请换个条件再试。";
    }
    if (!clean && isStreaming) {
      return '<span class="streaming-cursor"></span>';
    }

    const paragraphs = clean.split(/\n{2,}/).filter((p) => p.length > 0);
    const htmlBlocks = paragraphs.map((para) => {
      let safe = escapeHtml(para);
      // 温和支持粗体：用 [\s\S] 允许跨行，避免与商品编号互相吞字符
      safe = safe.replace(/\*\*([\s\S]+?)\*\*/g, "<strong>$1</strong>");
      // 将商品编号 JK001~JK010 转换为可点击引用芯片
      safe = safe.replace(/\b(JK\d{3})\b/g, (match) => {
        const p = state.products.find((item) => item.product_id === match);
        const titleAttr = p ? escapeHtml(`${p.name} · ¥${p.price}`) : match;
        return `<button type="button" class="product-ref-chip" data-product-id="${match}" title="查看 ${titleAttr}">${match}</button>`;
      });
      safe = safe.replace(/\n/g, "<br />");
      return `<p>${safe}</p>`;
    });

    if (isStreaming) {
      if (htmlBlocks.length > 0) {
        htmlBlocks[htmlBlocks.length - 1] = htmlBlocks[htmlBlocks.length - 1].replace(
          /<\/p>$/,
          '<span class="streaming-cursor"></span></p>'
        );
      } else {
        htmlBlocks.push('<p><span class="streaming-cursor"></span></p>');
      }
    }
    return htmlBlocks.join("");
  }

  // =========================================================================
  // 本地持久化与主题管理
  // =========================================================================

  function loadLocalState() {
    try {
      const savedTheme = localStorage.getItem(STORAGE_KEYS.THEME);
      if (savedTheme === "dark" || savedTheme === "light") {
        document.documentElement.setAttribute("data-theme", savedTheme);
      }
    } catch (_) {}

    try {
      const rawSettings = localStorage.getItem(STORAGE_KEYS.SETTINGS);
      if (rawSettings) {
        // 只接受两个布尔开关；旧版本可能残留 model/baseUrl/apiKey，直接忽略
        const parsed = JSON.parse(rawSettings);
        if (parsed && typeof parsed === "object") {
          state.settings.useRag = parsed.useRag !== false;
          state.settings.useHistory = parsed.useHistory !== false;
        }
      }
    } catch (_) {}

    try {
      const rawConvs = localStorage.getItem(STORAGE_KEYS.CONVERSATIONS);
      if (rawConvs) {
        const parsed = JSON.parse(rawConvs);
        if (Array.isArray(parsed)) {
          state.conversations = parsed;
        }
      }
    } catch (_) {}

    if (state.conversations.length === 0) {
      createConversation(false);
    } else {
      state.activeId = state.conversations[0].id;
    }

    syncRagToggleUI();
  }

  // 将当前所有会话历史持久化到浏览器 localStorage
  function persistConversations() {
    try {
      localStorage.setItem(STORAGE_KEYS.CONVERSATIONS, JSON.stringify(state.conversations));
    } catch (_) {}
  }

  // 将用户偏好设置（历史上下文、RAG 开关等）持久化到 localStorage
  function persistSettings() {
    try {
      localStorage.setItem(STORAGE_KEYS.SETTINGS, JSON.stringify(state.settings));
    } catch (_) {}
  }

  // 在浅色与深色主题间切换并持久化主题偏好
  function toggleTheme() {
    const current = document.documentElement.getAttribute("data-theme") || "light";
    const next = current === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try {
      localStorage.setItem(STORAGE_KEYS.THEME, next);
    } catch (_) {}
  }

  // 同步底部 RAG 开关芯片的激活态样式
  function syncRagToggleUI() {
    el.ragToggleChip.classList.toggle("active", Boolean(state.settings.useRag));
  }

  // =========================================================================
  // 会话管理
  // =========================================================================

  function getActiveConversation() {
    return state.conversations.find((c) => c.id === state.activeId) || null;
  }

  // 创建新会话（若已存在空白会话则直接复用），并切换到该会话
  function createConversation(focusInput = true) {
    if (state.isStreaming) stopStreaming();

    // 若当前已有空白新对话，直接复用避免堆积空记录
    const existingEmpty = state.conversations.find((c) => c.messages.length === 0);
    if (existingEmpty) {
      state.activeId = existingEmpty.id;
      renderConversationList();
      renderActiveChat();
      if (focusInput) el.chatInput.focus();
      return;
    }

    const conv = {
      id: uid(),
      title: "新对话",
      createdAt: Date.now(),
      messages: [],
    };
    state.conversations.unshift(conv);
    state.activeId = conv.id;
    persistConversations();
    renderConversationList();
    renderActiveChat();
    if (focusInput) el.chatInput.focus();
  }

  // 切换当前激活会话并重新渲染会话列表与消息区
  function switchConversation(id) {
    if (state.isStreaming) stopStreaming();
    state.activeId = id;
    renderConversationList();
    renderActiveChat();
    if (window.innerWidth <= 820) {
      el.appShell.classList.add("sidebar-collapsed");
    }
  }

  // 删除指定会话记录；若删到空列表则自动回到空白新对话
  function deleteConversation(id, event) {
    event.stopPropagation();
    if (state.isStreaming && state.activeId === id) {
      stopStreaming();
    }
    state.conversations = state.conversations.filter((c) => c.id !== id);
    if (state.conversations.length === 0) {
      createConversation(false);
    } else if (state.activeId === id) {
      state.activeId = state.conversations[0].id;
    }
    persistConversations();
    renderConversationList();
    renderActiveChat();
  }

  // 渲染左侧历史会话列表并绑定切换与删除事件
  function renderConversationList() {
    el.conversationList.innerHTML = "";
    if (state.conversations.length === 0) {
      el.conversationList.innerHTML = '<div class="conv-empty-hint">暂无历史对话</div>';
      return;
    }

    state.conversations.forEach((conv) => {
      const item = document.createElement("div");
      item.className = `conv-item${conv.id === state.activeId ? " active" : ""}`;
      item.innerHTML = `
        <span class="conv-item-title">${escapeHtml(conv.title)}</span>
        <button class="conv-delete-btn" type="button" title="删除对话" aria-label="删除对话">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">
            <path d="M4 4l8 8M12 4l-8 8" />
          </svg>
        </button>
      `;
      item.addEventListener("click", () => switchConversation(conv.id));
      item.querySelector(".conv-delete-btn").addEventListener("click", (ev) => deleteConversation(conv.id, ev));
      el.conversationList.appendChild(item);
    });
  }

  // =========================================================================
  // 渲染对话区
  // =========================================================================

  function renderActiveChat() {
    const conv = getActiveConversation();
    if (!conv) return;

    el.currentChatTitle.textContent = conv.title;
    const hasMessages = conv.messages.length > 0;
    el.welcomeView.classList.toggle("hidden", hasMessages);
    el.messageList.innerHTML = "";

    conv.messages.forEach((msg, index) => {
      el.messageList.appendChild(createMessageNode(msg, index));
    });

    scrollChatToBottom(false);
  }

  // 构建单条用户或助手消息的 DOM 节点（含轨迹、正文、关联商品与操作按钮）
  function createMessageNode(msg, msgIndex) {
    const row = document.createElement("div");
    row.className = `msg-row ${msg.role}`;
    row.dataset.msgId = msg.id;

    if (msg.role === "user") {
      row.innerHTML = `<div class="user-bubble">${escapeHtml(msg.content)}</div>`;
      return row;
    }

    const streaming = Boolean(msg.streaming);
    const hasThought = Boolean(msg.thought);
    const thoughtHtml = hasThought ? buildThoughtHtml(msg.thought) : "";
    const noticeHtml = msg.notice
      ? `<div class="demo-notice"><span>⚡</span><span>${escapeHtml(msg.notice)}</span></div>`
      : "";
    const mentionedHtml = buildMentionedProductsHtml(msg.content, streaming);

    row.innerHTML = `
      <div class="assistant-frame">
        <div class="assistant-avatar${streaming ? " streaming" : ""}" aria-hidden="true">
          <svg viewBox="0 0 28 28" fill="none">
            <path d="M14 2.5C15.1 9.1 18.9 12.9 25.5 14C18.9 15.1 15.1 18.9 14 25.5C12.9 18.9 9.1 15.1 2.5 14C9.1 12.9 12.9 9.1 14 2.5Z" fill="url(#agyGrad)"/>
          </svg>
        </div>
        <div class="assistant-main">
          ${thoughtHtml}
          ${noticeHtml}
          <div class="assistant-content">${renderAssistantTextHtml(msg.content, streaming)}</div>
          ${mentionedHtml}
          ${
            streaming
              ? ""
              : `<div class="msg-actions">
                  <button class="msg-action-btn" data-action="copy" type="button" title="复制回复">
                    <svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
                      <rect x="6" y="6" width="9" height="9" rx="2" />
                      <path d="M12 6V4.5A1.5 1.5 0 0 0 10.5 3h-6A1.5 1.5 0 0 0 3 4.5v6A1.5 1.5 0 0 0 4.5 12H6" />
                    </svg>
                    <span>复制</span>
                  </button>
                  <button class="msg-action-btn" data-action="regen" type="button" title="重新生成">
                    <svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
                      <path d="M14.5 9a5.5 5.5 0 1 1-1.4-3.7" />
                      <path d="M14.5 3.5v2.8h-2.8" />
                    </svg>
                    <span>重新生成</span>
                  </button>
                  <button class="msg-action-btn${msg.feedback === "up" ? " active" : ""}" data-action="up" type="button" title="有帮助">
                    <svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
                      <path d="M5.5 8.5v6.5h-2a1 1 0 0 1-1-1V9.5a1 1 0 0 1 1-1h2Zm0 0 2.6-4.8a1.3 1.3 0 0 1 2.4.6v2.7h3.3a1.4 1.4 0 0 1 1.4 1.7l-.8 4.4a1.5 1.5 0 0 1-1.5 1.2H5.5" />
                    </svg>
                  </button>
                  <button class="msg-action-btn${msg.feedback === "down" ? " active" : ""}" data-action="down" type="button" title="待改进">
                    <svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
                      <path d="M12.5 9.5V3h2a1 1 0 0 1 1 1v4.5a1 1 0 0 1-1 1h-2Zm0 0-2.6 4.8a1.3 1.3 0 0 1-2.4-.6V11H4.2a1.4 1.4 0 0 1-1.4-1.7l.8-4.4A1.5 1.5 0 0 1 5.1 3.7h7.4" />
                    </svg>
                  </button>
                </div>`
          }
        </div>
      </div>
    `;

    // 绑定折叠面板点击事件
    const trigger = row.querySelector(".thought-trigger");
    if (trigger) {
      trigger.addEventListener("click", () => {
        msg.thought.expanded = !msg.thought.expanded;
        const acc = row.querySelector(".thought-accordion");
        if (acc) acc.classList.toggle("expanded", msg.thought.expanded);
      });
    }

    // 工具块使用原生 details：把展开状态写回数据，重渲染后保持用户选择
    row.querySelectorAll("details.tool-call-item").forEach((node) => {
      const toolId = node.dataset.toolId;
      const tool = (msg.thought.tools || []).find((item) => item.id === toolId);
      if (!tool) return;
      node.open = Boolean(tool.open);
      node.addEventListener("toggle", () => {
        tool.open = node.open;
      });
    });

    // 绑定内联商品编号芯片点击事件
    row.querySelectorAll(".product-ref-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        openProductModal(chip.dataset.productId);
      });
    });

    // 绑定回复底部自动识别的商品图卡片点击事件
    row.querySelectorAll(".mentioned-product-card").forEach((card) => {
      card.addEventListener("click", () => {
        openProductModal(card.dataset.previewId);
      });
    });

    // 绑定操作栏按钮
    row.querySelectorAll(".msg-action-btn").forEach((btn) => {
      btn.addEventListener("click", () => handleMessageAction(btn.dataset.action, msg, msgIndex, row));
    });

    return row;
  }

  // 渲染工具调用列表的可折叠 HTML（展示参数、四阶段明细、耗时与状态码）
  function buildToolCallsHtml(tools) {
    // 每次调用一个可折叠块：标题只放状态，展开后显示参数、阶段与结果
    if (!tools.length) return "";
    return `
      <div class="tool-call-list">
        ${tools
          .map((tool) => {
            const label = TOOL_LABELS[tool.name] || tool.name;
            const statusClass = tool.status === "running" ? "running" : tool.status === "blocked" ? "blocked" : "done";
            const statusText = tool.status === "running" ? "执行中" : tool.status === "blocked" ? "已拦截" : "完成";
            const meta = tool.durationMs ? `${tool.durationMs}ms` : "";
            const stageHtml = (tool.stages || [])
              .map((stage) => {
                const stageLabel = STAGE_LABELS[stage.name] || stage.name;
                const hitClass = stage.hit ? " hit" : "";
                return `<span class="tool-stage ${stage.ok ? "ok" : "fail"}${hitClass}">${escapeHtml(stageLabel)} ${Number(stage.ms || 0)}ms${stage.hit ? " · 命中" : ""}</span>`;
              })
              .join("");
            const cacheBadge = tool.cacheHit ? '<span class="tool-cache-badge">幂等命中</span>' : "";
            return `
              <details class="tool-call-item ${statusClass}" data-tool-id="${escapeHtml(tool.id)}"${tool.open ? " open" : ""}>
                <summary class="tool-call-head">
                  <span class="tool-name">${escapeHtml(label)}<span class="tool-raw-name">${escapeHtml(tool.name)}</span></span>
                  ${cacheBadge}
                  <span class="tool-status-badge ${statusClass}">${escapeHtml(tool.code || statusText)}</span>
                  ${meta ? `<span class="tool-duration">${escapeHtml(meta)}</span>` : ""}
                </summary>
                <div class="tool-call-body">
                  ${tool.args ? `<div class="tool-args"><span>参数</span><code>${escapeHtml(tool.args)}</code></div>` : ""}
                  ${stageHtml ? `<div class="tool-stage-list">${stageHtml}</div>` : ""}
                  ${tool.errors ? `<div class="tool-errors">${escapeHtml(tool.errors)}${tool.timeoutKind ? ` · ${escapeHtml(tool.timeoutKind)}` : ""}</div>` : ""}
                  ${tool.resultSummary ? `<div class="tool-summary"><span>结果</span>${escapeHtml(tool.resultSummary)}</div>` : ""}
                </div>
              </details>
            `;
          })
          .join("")}
      </div>
    `;
  }

  // 构建思考/检索与工具轨迹面板的折叠区 HTML
  function buildThoughtHtml(thought) {
    const isRunning = thought.status === "running";
    const expanded = Boolean(thought.expanded);
    const items = Array.isArray(thought.items) ? thought.items : [];
    const toolItems = Array.isArray(thought.tools) ? thought.tools : [];
    const toolCallsHtml = buildToolCallsHtml(toolItems);
    const engineLabel =
      thought.engine === "chromadb"
        ? "ChromaDB + BGE"
        : thought.engine === "disabled"
        ? "已关闭 RAG"
        : thought.engine === "sqlite"
        ? "SQLite 商品库"
        : "本地文本检索引擎";

    const itemsHtml = items.length
      ? `<div class="rag-hit-list">
          ${items
            .map((it) => {
              const sim = Number(it.similarity || 0);
              const highClass = sim >= 0.2 ? " high" : "";
              const srcLabel = SOURCE_LABELS[it.source] || it.source;
              return `
                <div class="rag-hit-item">
                  <div class="rag-hit-top">
                    <span class="source-tag ${escapeHtml(it.source)}">${escapeHtml(srcLabel)}</span>
                    <span class="sim-badge${highClass}">相似度 ${sim.toFixed(2)}</span>
                  </div>
                  <div class="rag-hit-text">${escapeHtml(it.document)}</div>
                </div>
              `;
            })
            .join("")}
        </div>`
      : `<div class="rag-hit-text">${
          isRunning ? "正在匹配 SQLite 商品表与向量知识片段..." : "本轮未使用或未命中外部向量知识片段。"
        }</div>`;

    const metaText = thought.durationMs ? formatDuration(thought.durationMs) : "";

    return `
      <div class="thought-accordion ${isRunning ? "running" : "done"}${expanded ? " expanded" : ""}">
        <button class="thought-trigger" type="button">
          <span class="thought-indicator"></span>
          <span class="thought-label">${escapeHtml(thought.label)}</span>
          ${metaText ? `<span class="thought-meta">${metaText}</span>` : ""}
          <svg class="thought-chevron" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
            <path d="M4 6l4 4 4-4" />
          </svg>
        </button>
        <div class="thought-body">
          ${toolCallsHtml}
          ${itemsHtml}
          <div class="rag-summary-bar">
            <span>SQLite 商品主数据：${thought.productCount || state.products.length} 件</span>
            <span>检索引擎：${escapeHtml(engineLabel)}</span>
          </div>
        </div>
      </div>
    `;
  }

  // 按消息 ID 原地替换页面上的消息节点，减少整列表重绘
  function updateMessageNode(msg) {
    const conv = getActiveConversation();
    if (!conv) return;
    const idx = conv.messages.findIndex((m) => m.id === msg.id);
    if (idx === -1) return;
    const oldNode = el.messageList.querySelector(`[data-msg-id="${msg.id}"]`);
    const freshNode = createMessageNode(msg, idx);
    if (oldNode) {
      oldNode.replaceWith(freshNode);
    } else {
      el.messageList.appendChild(freshNode);
    }
  }

  // 处理单条消息底部操作按钮（复制、重试、重新生成等）
  function handleMessageAction(action, msg, msgIndex, row) {
    if (action === "copy") {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(msg.content).then(() => showToast("已复制到剪贴板"));
      } else {
        showToast("当前浏览器不支持一键复制");
      }
      return;
    }

    if (action === "up" || action === "down") {
      msg.feedback = msg.feedback === action ? null : action;
      persistConversations();
      row.querySelectorAll('[data-action="up"], [data-action="down"]').forEach((b) => {
        b.classList.toggle("active", b.dataset.action === msg.feedback);
      });
      if (msg.feedback) {
        showToast(msg.feedback === "up" ? "感谢正向反馈" : "已记录改进反馈");
      }
      return;
    }

    if (action === "regen") {
      if (state.isStreaming) return;
      const conv = getActiveConversation();
      if (!conv) return;
      // 查找该条回复之前最近一条用户消息
      let userText = "";
      for (let i = msgIndex - 1; i >= 0; i--) {
        if (conv.messages[i].role === "user") {
          userText = conv.messages[i].content;
          conv.messages = conv.messages.slice(0, i);
          break;
        }
      }
      if (userText) {
        renderActiveChat();
        sendQuery(userText);
      }
    }
  }

  // 将对话滚动容器平滑或立即滚动到底部
  function scrollChatToBottom(smooth = true) {
    requestAnimationFrame(() => {
      el.chatScroll.scrollTo({
        top: el.chatScroll.scrollHeight,
        behavior: smooth ? "smooth" : "auto",
      });
    });
  }

  // =========================================================================
  // 发送消息与 SSE 流式解析
  // =========================================================================

  function updateComposerButtonState() {
    if (state.isStreaming) {
      el.sendBtn.disabled = false;
      el.sendBtn.classList.add("streaming");
      el.sendBtn.title = "停止生成";
    } else {
      el.sendBtn.classList.remove("streaming");
      el.sendBtn.disabled = el.chatInput.value.trim().length === 0;
      el.sendBtn.title = "发送消息";
    }
  }

  // 根据输入行数自适应调整底部输入框高度（上限 168px）
  function autoResizeTextarea() {
    el.chatInput.style.height = "auto";
    el.chatInput.style.height = `${Math.min(el.chatInput.scrollHeight, 168)}px`;
    updateComposerButtonState();
  }

  // 中断当前正在进行的 SSE 流式请求并恢复输入状态
  function stopStreaming() {
    if (state.abortController) {
      state.abortController.abort();
      state.abortController = null;
    }
    state.isStreaming = false;
    updateComposerButtonState();
  }

  // 发送用户问题到 /api/chat/stream 并消费 SSE 流式响应，更新消息与轨迹
  async function sendQuery(rawText) {
    const query = String(rawText ?? el.chatInput.value).trim();
    if (!query || state.isStreaming) return;

    const conv = getActiveConversation();
    if (!conv) return;

    // 首次发言自动生成会话标题
    if (conv.messages.length === 0) {
      conv.title = query.length > 18 ? `${query.slice(0, 18)}…` : query;
      el.currentChatTitle.textContent = conv.title;
      renderConversationList();
    }

    // 整理历史上下文（在追加当前问题之前）
    // 附带本地时间标签 timestamp，仅供后端本地归档判断，不会发送给 AI 模型
    const historyPayload = conv.messages
      .filter((m) => m.role === "user" || (m.role === "assistant" && m.content))
      .map((m) => ({
        role: m.role,
        content: m.content,
        timestamp: m.timestamp || Date.now(),
      }));

    const userMsg = {
      id: uid(),
      role: "user",
      content: query,
      timestamp: Date.now(),
    };

    const assistantMsg = {
      id: uid(),
      role: "assistant",
      content: "",
      streaming: true,
      feedback: null,
      notice: "",
      thought: {
        status: "running",
        label: state.settings.useRag ? "正在理解需求并准备调用工具..." : "正在读取 SQLite 商品库...",
        engine: state.settings.useRag ? state.status?.rag_engine || "chromadb" : "disabled",
        items: [],
        tools: [],
        productCount: state.products.length || 10,
        durationMs: 0,
        expanded: false,
      },
      timestamp: Date.now(),
    };

    conv.messages.push(userMsg, assistantMsg);
    el.welcomeView.classList.add("hidden");
    el.messageList.appendChild(createMessageNode(userMsg, conv.messages.length - 2));
    el.messageList.appendChild(createMessageNode(assistantMsg, conv.messages.length - 1));

    el.chatInput.value = "";
    autoResizeTextarea();
    scrollChatToBottom(true);

    state.isStreaming = true;
    state.abortController = new AbortController();
    updateComposerButtonState();

    try {
      const response = await fetch(`${API_BASE}/api/chat/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: state.abortController.signal,
        body: JSON.stringify({
          query,
          session_id: conv.id,
          history: historyPayload,
          use_rag: state.settings.useRag,
          use_history: state.settings.useHistory,
        }),
      });

      if (!response.ok || !response.body) {
        throw new Error(`HTTP ${response.status}`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const frames = buffer.split("\n\n");
        buffer = frames.pop() || "";

        for (const frame of frames) {
          if (!frame.trim()) continue;
          let eventName = "message";
          const dataLines = [];

          for (const line of frame.split("\n")) {
            if (line.startsWith("event:")) {
              eventName = line.slice(6).trim();
            } else if (line.startsWith("data:")) {
              dataLines.push(line.slice(5).trim());
            }
          }

          if (!dataLines.length) continue;
          let payload = {};
          try {
            payload = JSON.parse(dataLines.join("\n"));
          } catch (_) {
            continue;
          }

          handleSseEvent(eventName, payload, assistantMsg);
        }
      }
    } catch (err) {
      if (err && err.name === "AbortError") {
        assistantMsg.thought.status = "done";
        assistantMsg.thought.label = "已手动停止生成";
        if (!assistantMsg.content) {
          assistantMsg.content = "已停止本次生成。";
        }
      } else {
        assistantMsg.thought.status = "done";
        assistantMsg.thought.label = "请求连接异常";
        assistantMsg.content = `未能连接到 WebUI 后端服务（${err.message || "网络异常"}）。请确认已通过 python webui.py 启动本地服务。`;
      }
    } finally {
      assistantMsg.streaming = false;
      if (assistantMsg.thought.status === "running") {
        assistantMsg.thought.status = "done";
      }
      state.isStreaming = false;
      state.abortController = null;
      updateMessageNode(assistantMsg);
      persistConversations();
      updateComposerButtonState();
      scrollChatToBottom(true);
    }
  }

  // 分发后端推送的 SSE 事件（step/tool_call/tool_result/retrieval/delta/notice/done）
  function handleSseEvent(eventName, payload, assistantMsg) {
    if (eventName === "step") {
      assistantMsg.thought.label = payload.label || "正在处理...";
      updateMessageNode(assistantMsg);
      return;
    }

    if (eventName === "retrieval") {
      assistantMsg.thought.engine = payload.engine || "fallback";
      assistantMsg.thought.items = Array.isArray(payload.items) ? payload.items : [];
      assistantMsg.thought.productCount = payload.product_count ?? state.products.length;
      assistantMsg.thought.durationMs = payload.duration_ms || 0;
      const count = assistantMsg.thought.items.length;
      assistantMsg.thought.label =
        payload.engine === "disabled"
          ? `已加载 SQLite 商品库 (${assistantMsg.thought.productCount} 件)`
          : `已检索 SQLite (${assistantMsg.thought.productCount} 件) · 命中 ${count} 条知识片段`;
      updateMessageNode(assistantMsg);
      return;
    }

    if (eventName === "notice") {
      assistantMsg.notice = `已切换至本地演示回复（原因：${payload.reason || "网络或接口不可用"}）`;
      updateMessageNode(assistantMsg);
      return;
    }

    if (eventName === "tool_call") {
      // 工具开始执行：先插入一条 running 状态的轨迹，面板可即时反馈
      if (!Array.isArray(assistantMsg.thought.tools)) assistantMsg.thought.tools = [];
      assistantMsg.thought.tools.push({
        id: payload.id || uid(),
        name: payload.name || "unknown_tool",
        args: payload.args_preview || "",
        status: "running",
        code: "",
        durationMs: 0,
        summary: "",
        errors: "",
        stages: [],
        cacheHit: false,
        resultSummary: "",
        timeoutKind: "",
        open: false,
      });
      const toolLabel = TOOL_LABELS[payload.name] || payload.name || "工具";
      assistantMsg.thought.label = `正在调用工具 ${toolLabel}…`;
      updateMessageNode(assistantMsg);
      return;
    }

    if (eventName === "tool_result") {
      // 工具结束：按 id 更新轨迹状态；失败时保留错误码作为拦截证据
      const toolsList = assistantMsg.thought.tools || [];
      const tool = toolsList.find((item) => item.id === payload.id);
      if (tool) {
        tool.status = payload.ok ? "done" : "blocked";
        tool.code = payload.code || "";
        tool.durationMs = payload.duration_ms || 0;
        tool.summary = payload.summary || "";
        tool.errors = payload.ok ? "" : `参数/执行错误：${payload.code || "E_INTERNAL"}`;
        // 阶段/幂等/结果全部来自后端事件，前端不自行推测
        tool.stages = Array.isArray(payload.stages) ? payload.stages : [];
        tool.cacheHit = Boolean(payload.cache_hit);
        tool.resultSummary = payload.result_summary || "";
        tool.timeoutKind = payload.timeout_kind || "";
      }
      const total = toolsList.length;
      const blocked = toolsList.filter((item) => item.status === "blocked").length;
      assistantMsg.thought.label = blocked
        ? `已调用 ${total} 个工具 · ${blocked} 次被拦截`
        : `已调用 ${total} 个工具，正在整理结果…`;
      updateMessageNode(assistantMsg);
      return;
    }

    if (eventName === "delta") {
      // 后端流式事件使用 {"delta": "..."}，此处兼容 {"content": "..."}
      assistantMsg.content += payload.delta ?? payload.content ?? "";
      // 每次收到分片都至少刷新一次，避免首片为空时界面长时间无反馈
      const row = el.messageList.querySelector(`[data-msg-id="${assistantMsg.id}"]`);
      const contentBox = row?.querySelector(".assistant-content");
      if (contentBox) {
        contentBox.innerHTML = renderAssistantTextHtml(assistantMsg.content, true);
      } else {
        updateMessageNode(assistantMsg);
      }
      scrollChatToBottom(false);
      return;
    }

    if (eventName === "done") {
      // 兜底：若未收到任何 delta 但 done 里带了完整 answer，直接使用
      if (!assistantMsg.content && payload.answer) {
        assistantMsg.content = String(payload.answer);
      }
      assistantMsg.thought.status = "done";
      assistantMsg.thought.durationMs = payload.duration_ms || assistantMsg.thought.durationMs;
      // 真实统计命中条数与工具调用次数，替换此前的“未定义”占位
      const count = Array.isArray(assistantMsg.thought.items) ? assistantMsg.thought.items.length : 0;
      const toolCount = Array.isArray(assistantMsg.thought.tools) ? assistantMsg.thought.tools.length : 0;
      const modeSuffix = payload.mode === "demo" ? " · 本地演示" : "";
      const toolSuffix = toolCount ? `已调用 ${toolCount} 个工具 · ` : "";
      assistantMsg.thought.label =
        assistantMsg.thought.engine === "disabled"
          ? `已完成检索与生成 · SQLite ${assistantMsg.thought.productCount} 件${modeSuffix}`
          : `${toolSuffix}命中 ${count} 条知识片段${modeSuffix}`;
      updateMessageNode(assistantMsg);
      return;
    }

    if (eventName === "error") {
      assistantMsg.notice = payload.message || "生成过程中出现异常";
      updateMessageNode(assistantMsg);
    }
  }

  // =========================================================================
  // 右侧辅助面板（商品目录 / 尺码指南 / 记忆架构）
  // =========================================================================

  function setRightPaneOpen(open, tabName) {
    el.appShell.classList.toggle("right-pane-open", open);
    el.toggleRightPaneBtn.classList.toggle("active", open);
    el.toggleRightPaneBtn.setAttribute("aria-expanded", String(open));
    if (tabName) {
      switchRightTab(tabName);
    }
  }

  // 切换右侧信息面板标签页（商品目录 / 尺码指南 / 记忆架构 / 工具验证）
  function switchRightTab(tabName) {
    el.paneTabs.forEach((t) => {
      const isActive = t.dataset.tab === tabName;
      t.classList.toggle("active", isActive);
      t.setAttribute("aria-selected", String(isActive));
    });
    el.tabCatalog.classList.toggle("active", tabName === "catalog");
    el.tabGuide.classList.toggle("active", tabName === "guide");
    el.tabArchitecture.classList.toggle("active", tabName === "architecture");
    el.tabReport.classList.toggle("active", tabName === "report");
    // 切到工具验证页时实时拉取报告，前端不写死任何通过率
    if (tabName === "report") {
      loadTestReport();
    }
  }

  // 从 /api/test-report 拉取最新的自动化安全与业务测试报告数据
  async function loadTestReport() {
    el.reportMeta.textContent = "正在读取测试报告...";
    try {
      const response = await fetch(`${API_BASE}/api/test-report`);
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.hint || data.error || `HTTP ${response.status}`);
      }
      renderTestReport(data);
    } catch (err) {
      el.reportTotal.textContent = "-";
      el.reportPassed.textContent = "-";
      el.reportFailed.textContent = "-";
      el.reportRate.textContent = "-";
      el.reportMeta.textContent = `读取失败：${err.message || "网络异常"}`;
      el.reportCaseList.innerHTML = "";
    }
  }

  // 将后端返回的测试报告汇总、分类统计与用例明细渲染到“工具验证”面板
  function renderTestReport(data) {
    el.reportTotal.textContent = String(data.total ?? 0);
    el.reportPassed.textContent = String(data.passed ?? 0);
    el.reportFailed.textContent = String(data.failed ?? 0);
    el.reportRate.textContent = `${data.pass_rate ?? 0}%`;
    el.reportMeta.textContent = `生成时间：${data.generated_at || "-"} · 来源：security_tests/report.md`;

    // 按类别分组展示，便于现场解释每一类防护
    const groups = {};
    (data.cases || []).forEach((item) => {
      const key = item.category || "其他";
      if (!groups[key]) groups[key] = [];
      groups[key].push(item);
    });

    el.reportCaseList.innerHTML = Object.keys(groups)
      .map((category) => {
        const cases = groups[category];
        const rows = cases
          .map(
            (item) => `
              <div class="report-case ${item.status === "PASS" ? "pass" : "fail"}">
                <span class="report-case-id">${escapeHtml(item.id)}</span>
                <span class="report-case-name">${escapeHtml(item.name)}</span>
                <span class="report-case-status">${escapeHtml(item.status)}</span>
                <div class="report-case-detail">${escapeHtml(item.detail || "")}</div>
              </div>
            `
          )
          .join("");
        return `
          <div class="report-group">
            <div class="report-group-title">${escapeHtml(category)} · ${cases.length} 条</div>
            ${rows}
          </div>
        `;
      })
      .join("");
  }

  // 根据搜索词与品类筛选条件渲染右侧商品目录卡片列表
  function renderCatalog() {
    if (state.staticMode) {
      renderStaticCatalog();
      return;
    }

    const q = state.catalogQuery.trim().toLowerCase();
    const filter = state.catalogFilter;

    const filtered = state.products.filter((p) => {
      const pType = String(p.product_type || "");
      if (filter !== "all" && !pType.includes(filter)) return false;
      if (!q) return true;
      const hay = `${p.product_id} ${p.name} ${p.product_type} ${p.color} ${p.design} ${p.style} ${p.material}`.toLowerCase();
      return hay.includes(q);
    });

    if (filtered.length === 0) {
      el.productCardList.innerHTML = '<div class="empty-placeholder">未找到符合条件的商品</div>';
      return;
    }

    el.productCardList.innerHTML = filtered
      .map((p) => {
        const swatch = colorToSwatchHex(p.color);
        const tags = (p.style_tags || []).map((t) => `<span class="style-chip">${escapeHtml(t)}</span>`).join("");
        return `
          <article class="product-card" data-card-id="${escapeHtml(p.product_id)}">
            <div class="product-card-main">
              <button class="product-thumb-btn" type="button" data-preview-id="${escapeHtml(p.product_id)}" title="查看大图与详情">
                <img src="${getProductImageUrl(p.product_id)}" alt="${escapeHtml(p.name)}" loading="lazy" />
                <span class="product-thumb-zoom" aria-hidden="true">
                  <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">
                    <circle cx="7" cy="7" r="4.2" />
                    <path d="m10.5 10.5 3 3" />
                  </svg>
                </span>
              </button>
              <div class="product-card-info">
                <div class="product-card-top">
                  <div class="product-id-line">
                    <span class="product-id-badge">${escapeHtml(p.product_id)}</span>
                    <span class="product-type-tag">${escapeHtml(p.product_type)}</span>
                  </div>
                  <span class="product-price">¥${formatPrice(p.price)}</span>
                </div>
                <h4 class="product-name" data-preview-id="${escapeHtml(p.product_id)}">${escapeHtml(p.name)}</h4>
                <div class="product-meta-row">
                  <span class="meta-pill">
                    <span class="color-swatch" style="background:${swatch}"></span>
                    ${escapeHtml(p.color)}
                  </span>
                  <span class="meta-pill">${escapeHtml(p.material)}</span>
                </div>
              </div>
            </div>
            <p class="product-design">${escapeHtml(p.design)}</p>
            <div class="product-card-foot">
              <div class="style-tags">${tags}</div>
              <button class="ask-product-btn" type="button" data-ask-id="${escapeHtml(p.product_id)}">咨询此款</button>
            </div>
          </article>
        `;
      })
      .join("");

    el.productCardList.querySelectorAll("[data-preview-id]").forEach((node) => {
      node.addEventListener("click", () => {
        openProductModal(node.dataset.previewId);
      });
    });

    el.productCardList.querySelectorAll(".ask-product-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const pid = btn.dataset.askId;
        const prod = state.products.find((item) => item.product_id === pid);
        if (!prod) return;
        const prompt = `请介绍一下 ${prod.product_id} ${prod.name} 的特点，并推荐适合它的搭配方案。`;
        if (window.innerWidth <= 1120) {
          setRightPaneOpen(false);
        }
        sendQuery(prompt);
      });
    });
  }

  // 清空筛选条件并在右侧目录中定位、高亮指定编号的商品卡片
  function focusProductInCatalog(productId) {
    state.catalogFilter = "all";
    state.catalogQuery = "";
    el.catalogSearch.value = "";
    el.catalogFilters.querySelectorAll(".filter-pill").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.filter === "all");
    });
    renderCatalog();
    setRightPaneOpen(true, "catalog");

    requestAnimationFrame(() => {
      const card = el.productCardList.querySelector(`[data-card-id="${productId}"]`);
      if (!card) return;
      card.scrollIntoView({ behavior: "smooth", block: "center" });
      card.classList.add("highlighted");
      setTimeout(() => card.classList.remove("highlighted"), 2000);
    });
  }

  // 渲染尺码指南页的裙装/上衣尺码表、工艺说明与知识库原文
  function renderGuide() {
    if (!state.guide) return;

    el.skirtSizeTable.innerHTML = state.guide.skirt_sizes
      .map(
        (row) => `
        <tr data-size="${escapeHtml(row.size)}">
          <td>${escapeHtml(row.size)}</td>
          <td>${escapeHtml(row.waist)}</td>
          <td>${escapeHtml(row.weight)}</td>
          <td>${escapeHtml(row.height)}</td>
        </tr>
      `
      )
      .join("");

    el.topSizeTable.innerHTML = state.guide.top_sizes
      .map(
        (row) => `
        <tr>
          <td>${escapeHtml(row.size)}</td>
          <td>${escapeHtml(row.shoulder)}</td>
          <td>${escapeHtml(row.chest)}</td>
          <td>${escapeHtml(row.length)}</td>
        </tr>
      `
      )
      .join("");

    el.craftNoteBox.innerHTML = `
      <strong>工艺说明：</strong>${escapeHtml(state.guide.craft_note)}<br />
      <strong>尺码提示：</strong>${escapeHtml(state.guide.skirt_tip)}
    `;

    // 按知识分组展示 vector_text/*.md
    const grouped = {
      suggestions: { title: "官方搭配建议", items: [] },
      after_sales: { title: "售后与退换说明", items: [] },
      product_notes: { title: "收货与商品注意事项", items: [] },
    };
    state.knowledgeDocs.forEach((doc) => {
      if (grouped[doc.source]) grouped[doc.source].items.push(doc.document);
    });

    el.knowledgeSummaryList.innerHTML = Object.entries(grouped)
      .map(
        ([key, group], idx) => `
        <details class="knowledge-card"${idx === 0 ? " open" : ""}>
          <summary>
            <span>${escapeHtml(group.title)}</span>
            <span class="section-tag">${group.items.length} 条</span>
          </summary>
          <ul>
            ${group.items.map((txt) => `<li>${escapeHtml(txt)}</li>`).join("")}
          </ul>
        </details>
      `
      )
      .join("");
  }

  // 按腰围 > 体重 > 身高优先级实时计算并高亮推荐尺码（与后端 check_size 一致）
  function updateSizeRecommendation() {
    if (!state.guide) return;
    const waist = parseFloat(el.calcWaist.value);
    const height = parseFloat(el.calcHeight.value);
    const weight = parseFloat(el.calcWeight.value);

    el.skirtSizeTable.querySelectorAll("tr").forEach((tr) => tr.classList.remove("recommended"));

    if (Number.isNaN(waist) && Number.isNaN(height) && Number.isNaN(weight)) {
      el.calcResult.textContent = "输入腰围、身高或体重，自动高亮对应推荐尺码";
      return;
    }

    let size = "M";
    let basis = "";

    if (!Number.isNaN(waist)) {
      basis = `腰围 ${waist}cm`;
      if (waist < 62) size = "XS";
      else if (waist < 66) size = "S";
      else if (waist < 70) size = "M";
      else if (waist < 74) size = "L";
      else size = "XL";
    } else if (!Number.isNaN(weight)) {
      basis = `体重 ${weight}kg`;
      if (weight <= 40) size = "XS";
      else if (weight <= 45) size = "S";
      else if (weight <= 50) size = "M";
      else if (weight <= 55) size = "L";
      else size = "XL";
    } else if (!Number.isNaN(height)) {
      basis = `身高 ${height}cm`;
      if (height < 155) size = "XS";
      else if (height < 160) size = "S";
      else if (height < 165) size = "M";
      else if (height < 170) size = "L";
      else size = "XL";
    }

    const row = el.skirtSizeTable.querySelector(`tr[data-size="${size}"]`);
    if (row) row.classList.add("recommended");
    el.calcResult.innerHTML = `按 ${escapeHtml(basis)} 推荐：<strong>${size} 码</strong>（YKK 滑扣支持 ±2cm 微调，腰臀差偏大可选大一码）`;
  }

  // 渲染“记忆架构”页的优先级栈、模型与向量引擎状态等运行信息
  function renderArchitecture() {
    if (!state.status) return;
    const st = state.status;

    el.priorityStack.innerHTML = (st.memory_priority || [])
      .map(
        (item) => `
        <div class="priority-item">
          <span class="priority-num">P${escapeHtml(item.level)}</span>
          <div>
            <div class="priority-title">${escapeHtml(item.name)}</div>
            <div class="priority-desc">${escapeHtml(item.desc)}</div>
          </div>
        </div>
      `
      )
      .join("");

    const ragLabel = st.rag_engine === "chromadb" ? "ChromaDB + BGE" : "本地文本回退";
    el.archModeBadge.textContent = st.rag_engine === "chromadb" ? "完整后端模式" : "轻量兼容模式";

    const cards = [
      { label: "推理模型", value: st.model || "deepseek-flash" },
      { label: "向量引擎", value: ragLabel },
      { label: "SQLite 商品", value: `${st.product_count} 件 (${st.product_source})` },
      { label: "向量集合", value: `${(st.vector_collections || []).length} 组 · ${st.vector_doc_count} 条` },
      { label: "API 通道", value: st.has_openai_sdk ? "openai SDK" : "stdlib SSE" },
      { label: "密钥配置", value: st.has_api_key ? "后端环境变量已配置" : "未配置" },
      { label: "运行环境", value: `Python ${st.python_version || "-"} · sqlite ${st.sqlite_version || "-"}` },
      { label: "向量模型", value: st.vector_ready ? "已预热" : "未预热 / 降级" },
    ];

    el.telemetryGrid.innerHTML = cards
      .map(
        (c) => `
        <div class="telemetry-card">
          <div class="telemetry-label">${escapeHtml(c.label)}</div>
          <div class="telemetry-value">${escapeHtml(c.value)}</div>
        </div>
      `
      )
      .join("");
  }

  // =========================================================================
  // 初始化数据拉取
  // =========================================================================

  async function bootstrapData() {
    try {
      const [statusRes, productsRes, guideRes] = await Promise.all([
        fetch(`${API_BASE}/api/status`).then((r) => r.json()),
        fetch(`${API_BASE}/api/products`).then((r) => r.json()),
        fetch(`${API_BASE}/api/guide`).then((r) => r.json()),
      ]);

      state.status = statusRes;
      state.products = productsRes.products || [];
      state.guide = guideRes.guide || null;
      state.knowledgeDocs = guideRes.knowledge_docs || [];

      el.sidebarProductCount.textContent = String(state.products.length);
      el.modelBadgeText.textContent = statusRes.model || "deepseek-flash";

      if (statusRes.rag_engine === "chromadb") {
        el.statusDot.className = "status-dot online";
        el.statusText.textContent = "Chroma + SQLite 就绪";
      } else {
        el.statusDot.className = "status-dot fallback";
        el.statusText.textContent = "SQLite 就绪 · 轻量检索";
      }

      renderCatalog();
      renderGuide();
      renderArchitecture();
      renderActiveChat();
    } catch (err) {
      el.statusDot.className = "status-dot";
      el.statusText.textContent = "后端未连接";
      state.staticMode = true;
      renderStaticCatalog();
    }
  }

  // =========================================================================
  // 设置弹窗
  // =========================================================================

  function openSettingsModal() {
    el.settingUseHistory.checked = Boolean(state.settings.useHistory);
    el.settingUseRag.checked = Boolean(state.settings.useRag);
    el.settingsModal.hidden = false;
  }

  // 关闭设置弹窗
  function closeSettingsModal() {
    el.settingsModal.hidden = true;
  }

  // 保存弹窗中的多轮历史与 RAG 开关设置并同步页面状态
  function saveSettings() {
    state.settings.useHistory = el.settingUseHistory.checked;
    state.settings.useRag = el.settingUseRag.checked;
    persistSettings();
    syncRagToggleUI();
    el.modelBadgeText.textContent = state.status?.model || "deepseek-flash";
    renderArchitecture();
    closeSettingsModal();
    showToast("设置已保存");
  }

  // =========================================================================
  // 事件绑定
  // =========================================================================

  function bindEvents() {
    el.collapseSidebarBtn.addEventListener("click", () => {
      el.appShell.classList.add("sidebar-collapsed");
    });

    el.expandSidebarBtn.addEventListener("click", () => {
      el.appShell.classList.remove("sidebar-collapsed");
    });

    el.drawerBackdrop.addEventListener("click", () => {
      if (window.innerWidth <= 820) {
        el.appShell.classList.add("sidebar-collapsed");
      }
      setRightPaneOpen(false);
    });

    el.brandHome.addEventListener("click", () => createConversation(true));
    el.newChatBtn.addEventListener("click", () => createConversation(true));

    el.openCatalogQuickBtn.addEventListener("click", () => setRightPaneOpen(true, "catalog"));
    el.openGuideQuickBtn.addEventListener("click", () => setRightPaneOpen(true, "guide"));
    el.openArchQuickBtn.addEventListener("click", () => setRightPaneOpen(true, "architecture"));
    el.backendStatusPill.addEventListener("click", () => setRightPaneOpen(true, "architecture"));

    el.toggleRightPaneBtn.addEventListener("click", () => {
      const isOpen = el.appShell.classList.contains("right-pane-open");
      setRightPaneOpen(!isOpen);
    });
    el.closeRightPaneBtn.addEventListener("click", () => setRightPaneOpen(false));

    el.paneTabs.forEach((tab) => {
      tab.addEventListener("click", () => switchRightTab(tab.dataset.tab));
    });

    // 工具验证页支持手动刷新，数据仍完全来自后端报告
    el.refreshReportBtn.addEventListener("click", loadTestReport);

    // 推荐卡片快捷发送
    el.suggestionGrid.querySelectorAll(".suggestion-card").forEach((card) => {
      card.addEventListener("click", () => sendQuery(card.dataset.prompt));
    });

    // 输入框自动增高与发送快捷键
    el.chatInput.addEventListener("input", autoResizeTextarea);
    el.chatInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        if (!state.isStreaming && el.chatInput.value.trim()) {
          sendQuery();
        }
      }
    });

    el.sendBtn.addEventListener("click", () => {
      if (state.isStreaming) {
        stopStreaming();
      } else {
        sendQuery();
      }
    });

    el.ragToggleChip.addEventListener("click", () => {
      state.settings.useRag = !state.settings.useRag;
      persistSettings();
      syncRagToggleUI();
      showToast(state.settings.useRag ? "已开启 RAG 知识增强" : "已暂停 RAG 检索（仅用 SQLite 商品库）");
    });

    el.composerCatalogChip.addEventListener("click", () => setRightPaneOpen(true, "catalog"));
    el.composerSizeChip.addEventListener("click", () => setRightPaneOpen(true, "guide"));

    // 商品目录筛选与搜索
    el.catalogSearch.addEventListener("input", (e) => {
      state.catalogQuery = e.target.value;
      renderCatalog();
    });

    el.catalogFilters.querySelectorAll(".filter-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        state.catalogFilter = pill.dataset.filter;
        el.catalogFilters.querySelectorAll(".filter-pill").forEach((b) => b.classList.toggle("active", b === pill));
        renderCatalog();
      });
    });

    // 尺码实时测算
    [el.calcWaist, el.calcHeight, el.calcWeight].forEach((input) => {
      input.addEventListener("input", updateSizeRecommendation);
    });

    // 主题与设置
    el.themeToggleBtn.addEventListener("click", toggleTheme);
    el.openSettingsBtn.addEventListener("click", openSettingsModal);
    el.closeSettingsBtn.addEventListener("click", closeSettingsModal);
    el.cancelSettingsBtn.addEventListener("click", closeSettingsModal);
    el.saveSettingsBtn.addEventListener("click", saveSettings);
    el.settingsModal.addEventListener("click", (e) => {
      if (e.target === el.settingsModal) closeSettingsModal();
    });

    el.clearAllChatsBtn.addEventListener("click", () => {
      if (state.isStreaming) stopStreaming();
      state.conversations = [];
      createConversation(false);
      persistConversations();
      closeSettingsModal();
      showToast("已清空全部本地对话");
    });

    el.closeProductModalBtn.addEventListener("click", closeProductModal);
    el.productModal.addEventListener("click", (e) => {
      if (e.target === el.productModal) closeProductModal();
    });

    el.productModalAskBtn.addEventListener("click", () => {
      if (!activeModalProductId) return;
      const prod = state.products.find((item) => item.product_id === activeModalProductId);
      closeProductModal();
      if (prod) {
        if (window.innerWidth <= 1120) setRightPaneOpen(false);
        sendQuery(`请介绍一下 ${prod.product_id} ${prod.name} 的设计特点、面料和适合风格。`);
      }
    });

    el.productModalOutfitBtn.addEventListener("click", () => {
      if (!activeModalProductId) return;
      const prod = state.products.find((item) => item.product_id === activeModalProductId);
      closeProductModal();
      if (prod) {
        if (window.innerWidth <= 1120) setRightPaneOpen(false);
        sendQuery(`${prod.product_id} ${prod.name} 适合和店里哪几件单品搭配成套？`);
      }
    });

    // 全局快捷键
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        createConversation(true);
      } else if (e.key === "Escape") {
        if (!el.productModal.hidden) closeProductModal();
        else if (!el.settingsModal.hidden) closeSettingsModal();
      }
    });

    // 小屏默认收起左侧栏，宽屏默认展开右侧商品目录以便展示
    if (window.innerWidth <= 820) {
      el.appShell.classList.add("sidebar-collapsed");
    } else if (window.innerWidth >= 1280) {
      setRightPaneOpen(true, "catalog");
    }
  }

  // 启动
  loadLocalState();
  bindEvents();
  renderConversationList();
  renderActiveChat();
  updateComposerButtonState();
  bootstrapData();
})();

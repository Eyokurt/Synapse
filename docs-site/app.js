(function () {
  'use strict';

  var THEME_KEY = 'synapse-docs-theme';

  var state = {
    docs: null,
    sections: [],
    filteredSections: [],
    activeSectionId: null,
    searchQuery: '',
    tocObserver: null
  };

  var els = {
    brandLink: document.getElementById('brand-link'),
    searchInput: document.getElementById('docs-search'),
    searchClearBtn: document.getElementById('search-clear-btn'),
    searchKbd: document.getElementById('search-shortcut-hint'),
    themeToggleBtn: document.getElementById('theme-toggle-btn'),
    mobileMenuBtn: document.getElementById('mobile-menu-btn'),
    mobileCloseBtn: document.getElementById('mobile-close-btn'),
    drawerBackdrop: document.getElementById('drawer-backdrop'),
    sidebar: document.getElementById('sidebar'),
    sidebarNav: document.getElementById('sidebar-nav'),
    mainContent: document.getElementById('main-content'),
    stateLoading: document.getElementById('state-loading'),
    stateError: document.getElementById('state-error'),
    errorMessage: document.getElementById('error-message'),
    retryLoadBtn: document.getElementById('retry-load-btn'),
    stateEmpty: document.getElementById('state-empty'),
    emptySearchDescription: document.getElementById('empty-search-description'),
    emptyClearBtn: document.getElementById('empty-clear-btn'),
    docArticle: document.getElementById('doc-article'),
    docGroup: document.getElementById('doc-group'),
    docTitle: document.getElementById('doc-title'),
    docSummary: document.getElementById('doc-summary'),
    docBody: document.getElementById('doc-body'),
    docPager: document.getElementById('doc-pager'),
    tocAside: document.getElementById('toc-aside'),
    tocNav: document.getElementById('toc-nav')
  };

  function slugify(text) {
    return String(text || '')
      .toLowerCase()
      .trim()
      .replace(/[^a-z0-9\s-]/g, '')
      .replace(/\s+/g, '-')
      .replace(/-+/g, '-') || 'section';
  }

  function createSvg(paths, className) {
    var svgNS = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '2');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');
    if (className) svg.setAttribute('class', className);

    paths.forEach(function (item) {
      var node = document.createElementNS(svgNS, item.tag);
      Object.keys(item.attrs).forEach(function (k) {
        node.setAttribute(k, item.attrs[k]);
      });
      svg.appendChild(node);
    });
    return svg;
  }

  function makeCopyIcon() {
    return createSvg([
      { tag: 'rect', attrs: { x: '9', y: '9', width: '13', height: '13', rx: '2', ry: '2' } },
      { tag: 'path', attrs: { d: 'M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1' } }
    ], 'icon-sm');
  }

  function makeCheckIcon() {
    return createSvg([
      { tag: 'polyline', attrs: { points: '20 6 9 17 4 12' } }
    ], 'icon-sm');
  }

  function makeInfoIcon() {
    return createSvg([
      { tag: 'circle', attrs: { cx: '12', cy: '12', r: '10' } },
      { tag: 'line', attrs: { x1: '12', y1: '16', x2: '12', y2: '12' } },
      { tag: 'line', attrs: { x1: '12', y1: '8', x2: '12.01', y2: '8' } }
    ], 'icon callout-icon');
  }

  function makeWarningIcon() {
    return createSvg([
      { tag: 'path', attrs: { d: 'M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z' } },
      { tag: 'line', attrs: { x1: '12', y1: '9', x2: '12', y2: '13' } },
      { tag: 'line', attrs: { x1: '12', y1: '17', x2: '12.01', y2: '17' } }
    ], 'icon callout-icon');
  }

  /* ========================================================================
     Theme Management
     ======================================================================== */

  function syncThemeButton() {
    var current = document.documentElement.getAttribute('data-theme') || 'light';
    var isDark = current === 'dark';
    els.themeToggleBtn.setAttribute('aria-pressed', String(isDark));
    els.themeToggleBtn.setAttribute('aria-label', isDark ? 'Switch to light theme' : 'Switch to dark theme');
  }

  function toggleTheme() {
    var current = document.documentElement.getAttribute('data-theme') || 'light';
    var next = current === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    try {
      localStorage.setItem(THEME_KEY, next);
    } catch (e) {
      // Ignore storage errors in restricted environments
    }
    syncThemeButton();
  }

  /* ========================================================================
     Mobile Drawer
     ======================================================================== */

  function setDrawerOpen(open) {
    els.sidebar.classList.toggle('is-open', open);
    els.drawerBackdrop.hidden = !open;
    els.mobileMenuBtn.setAttribute('aria-expanded', String(open));
    if (open) {
      els.mobileCloseBtn.focus();
    }
  }

  /* ========================================================================
     View States
     ======================================================================== */

  function showView(viewName) {
    els.stateLoading.hidden = viewName !== 'loading';
    els.stateError.hidden = viewName !== 'error';
    els.stateEmpty.hidden = viewName !== 'empty';
    els.docArticle.hidden = viewName !== 'article';
    els.tocAside.style.visibility = viewName === 'article' ? 'visible' : 'hidden';
  }

  function showError(message) {
    if (message) {
      els.errorMessage.textContent = message;
    }
    els.sidebarNav.innerHTML = '';
    showView('error');
  }

  /* ========================================================================
     Search & Filtering
     ======================================================================== */

  function sectionMatchesQuery(section, query) {
    if (!query) return true;
    var q = query.toLowerCase();
    if ((section.title || '').toLowerCase().indexOf(q) !== -1) return true;
    if ((section.summary || '').toLowerCase().indexOf(q) !== -1) return true;
    if ((section.group || '').toLowerCase().indexOf(q) !== -1) return true;
    if (!Array.isArray(section.blocks)) return false;

    for (var i = 0; i < section.blocks.length; i++) {
      var b = section.blocks[i];
      if (b.text && b.text.toLowerCase().indexOf(q) !== -1) return true;
      if (b.title && b.title.toLowerCase().indexOf(q) !== -1) return true;
      if (b.code && b.code.toLowerCase().indexOf(q) !== -1) return true;
      if (Array.isArray(b.items)) {
        for (var j = 0; j < b.items.length; j++) {
          if (String(b.items[j]).toLowerCase().indexOf(q) !== -1) return true;
        }
      }
      if (Array.isArray(b.rows)) {
        for (var r = 0; r < b.rows.length; r++) {
          if (b.rows[r].join(' ').toLowerCase().indexOf(q) !== -1) return true;
        }
      }
    }
    return false;
  }

  function applySearch(query) {
    state.searchQuery = query.trim();
    var hasQuery = state.searchQuery.length > 0;
    els.searchClearBtn.hidden = !hasQuery;
    els.searchKbd.hidden = hasQuery;

    state.filteredSections = state.sections.filter(function (s) {
      return sectionMatchesQuery(s, state.searchQuery);
    });

    renderSidebar();

    if (state.filteredSections.length === 0) {
      els.emptySearchDescription.textContent =
        'No sections matched "' + state.searchQuery + '". Try another term or clear the filter.';
      showView('empty');
      return;
    }

    var stillVisible = state.filteredSections.some(function (s) {
      return s.id === state.activeSectionId;
    });
    if (!stillVisible) {
      renderSection(state.filteredSections[0].id, false);
    } else {
      showView('article');
    }
  }

  function clearSearch() {
    els.searchInput.value = '';
    applySearch('');
    els.searchInput.focus();
  }

  /* ========================================================================
     Sidebar Rendering
     ======================================================================== */

  function renderSidebar() {
    els.sidebarNav.innerHTML = '';

    if (state.filteredSections.length === 0) {
      var emptyMsg = document.createElement('p');
      emptyMsg.className = 'sidebar-empty';
      emptyMsg.textContent = 'No matching sections.';
      els.sidebarNav.appendChild(emptyMsg);
      return;
    }

    var groups = [];
    var groupMap = Object.create(null);

    state.filteredSections.forEach(function (section) {
      var groupName = section.group || 'General';
      if (!groupMap[groupName]) {
        groupMap[groupName] = [];
        groups.push(groupName);
      }
      groupMap[groupName].push(section);
    });

    groups.forEach(function (groupName) {
      var groupEl = document.createElement('div');
      groupEl.className = 'sidebar-group';

      var heading = document.createElement('p');
      heading.className = 'sidebar-group-title';
      heading.textContent = groupName;
      groupEl.appendChild(heading);

      var list = document.createElement('ul');
      list.className = 'sidebar-list';

      groupMap[groupName].forEach(function (section) {
        var li = document.createElement('li');
        var a = document.createElement('a');
        a.href = '#' + encodeURIComponent(section.id);
        a.className = 'sidebar-link' + (section.id === state.activeSectionId ? ' is-active' : '');
        a.textContent = section.title;
        if (section.id === state.activeSectionId) {
          a.setAttribute('aria-current', 'page');
        }
        a.addEventListener('click', function () {
          setDrawerOpen(false);
        });
        li.appendChild(a);
        list.appendChild(li);
      });

      groupEl.appendChild(list);
      els.sidebarNav.appendChild(groupEl);
    });
  }

  /* ========================================================================
     Clipboard Helper (works on HTTP and file://)
     ======================================================================== */

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var textarea = document.createElement('textarea');
      textarea.value = text;
      textarea.style.position = 'fixed';
      textarea.style.opacity = '0';
      document.body.appendChild(textarea);
      textarea.select();
      try {
        var ok = document.execCommand('copy');
        document.body.removeChild(textarea);
        if (ok) resolve();
        else reject(new Error('Copy command failed'));
      } catch (err) {
        document.body.removeChild(textarea);
        reject(err);
      }
    });
  }

  /* ========================================================================
     Block Renderers
     ======================================================================== */

  function renderCodeBlock(block) {
    var wrapper = document.createElement('div');
    wrapper.className = 'code-block';

    var header = document.createElement('div');
    header.className = 'code-header';

    var meta = document.createElement('div');
    meta.className = 'code-meta';

    if (block.title) {
      var titleEl = document.createElement('span');
      titleEl.className = 'code-title';
      titleEl.textContent = block.title;
      meta.appendChild(titleEl);
    }

    if (block.lang) {
      var langEl = document.createElement('span');
      langEl.className = 'code-lang';
      langEl.textContent = block.lang;
      meta.appendChild(langEl);
    }

    var copyBtn = document.createElement('button');
    copyBtn.type = 'button';
    copyBtn.className = 'copy-btn';
    copyBtn.setAttribute('aria-label', 'Copy code to clipboard');

    var copyLabel = document.createElement('span');
    copyLabel.textContent = 'Copy';
    copyBtn.appendChild(makeCopyIcon());
    copyBtn.appendChild(copyLabel);

    var resetTimer = null;
    copyBtn.addEventListener('click', function () {
      copyText(block.code || '').then(function () {
        if (resetTimer) clearTimeout(resetTimer);
        copyBtn.classList.add('is-copied');
        copyBtn.innerHTML = '';
        copyBtn.appendChild(makeCheckIcon());
        var doneLabel = document.createElement('span');
        doneLabel.textContent = 'Copied';
        copyBtn.appendChild(doneLabel);

        resetTimer = setTimeout(function () {
          copyBtn.classList.remove('is-copied');
          copyBtn.innerHTML = '';
          copyBtn.appendChild(makeCopyIcon());
          var lbl = document.createElement('span');
          lbl.textContent = 'Copy';
          copyBtn.appendChild(lbl);
        }, 2000);
      }).catch(function () {
        copyLabel.textContent = 'Failed';
      });
    });

    header.appendChild(meta);
    header.appendChild(copyBtn);

    var pre = document.createElement('pre');
    pre.className = 'code-pre';
    var code = document.createElement('code');
    code.textContent = block.code || '';
    pre.appendChild(code);

    wrapper.appendChild(header);
    wrapper.appendChild(pre);
    return wrapper;
  }

  function renderTableBlock(block) {
    var wrap = document.createElement('div');
    wrap.className = 'table-wrap';

    var table = document.createElement('table');
    table.className = 'doc-table';

    if (Array.isArray(block.headers) && block.headers.length > 0) {
      var thead = document.createElement('thead');
      var tr = document.createElement('tr');
      block.headers.forEach(function (h) {
        var th = document.createElement('th');
        th.scope = 'col';
        th.textContent = h;
        tr.appendChild(th);
      });
      thead.appendChild(tr);
      table.appendChild(thead);
    }

    if (Array.isArray(block.rows)) {
      var tbody = document.createElement('tbody');
      block.rows.forEach(function (row) {
        var tr = document.createElement('tr');
        row.forEach(function (cell) {
          var td = document.createElement('td');
          if (cell && typeof cell === 'object' && cell.href) {
            var a = document.createElement('a');
            a.href = cell.href;
            a.textContent = cell.label || cell.href;
            a.target = '_blank';
            a.rel = 'noopener noreferrer';
            a.style.fontFamily = 'var(--font-mono)';
            a.style.color = 'var(--accent-text)';
            td.appendChild(a);
          } else {
            td.textContent = cell;
          }
          tr.appendChild(td);
        });
        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
    }

    wrap.appendChild(table);
    return wrap;
  }

  function renderCalloutBlock(block) {
    var isWarning = block.variant === 'warning';
    var box = document.createElement('aside');
    box.className = 'callout' + (isWarning ? ' callout-warning' : '');
    box.setAttribute('role', 'note');

    box.appendChild(isWarning ? makeWarningIcon() : makeInfoIcon());

    var content = document.createElement('div');
    content.className = 'callout-content';

    if (block.title) {
      var title = document.createElement('p');
      title.className = 'callout-title';
      title.textContent = block.title;
      content.appendChild(title);
    }

    var text = document.createElement('p');
    text.className = 'callout-text';
    text.textContent = block.text || '';
    content.appendChild(text);

    box.appendChild(content);
    return box;
  }

  /* ========================================================================
     Section & TOC Rendering
     ======================================================================== */

  function renderToc(headings) {
    if (state.tocObserver) {
      state.tocObserver.disconnect();
      state.tocObserver = null;
    }

    els.tocNav.innerHTML = '';

    if (headings.length === 0) {
      els.tocAside.style.visibility = 'hidden';
      return;
    }

    els.tocAside.style.visibility = 'visible';
    var ul = document.createElement('ul');
    ul.className = 'toc-list';

    var linkMap = Object.create(null);

    headings.forEach(function (h, index) {
      var li = document.createElement('li');
      var a = document.createElement('a');
      a.href = '#' + encodeURIComponent(state.activeSectionId);
      a.className = 'toc-link' + (index === 0 ? ' is-active' : '');
      a.textContent = h.text;
      a.addEventListener('click', function (e) {
        e.preventDefault();
        var target = document.getElementById(h.id);
        if (target) {
          target.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      });
      li.appendChild(a);
      ul.appendChild(li);
      linkMap[h.id] = a;
    });

    els.tocNav.appendChild(ul);

    if ('IntersectionObserver' in window) {
      state.tocObserver = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            Object.keys(linkMap).forEach(function (id) {
              linkMap[id].classList.toggle('is-active', id === entry.target.id);
            });
          }
        });
      }, { rootMargin: '-80px 0px -70% 0px', threshold: 0 });

      headings.forEach(function (h) {
        var el = document.getElementById(h.id);
        if (el) state.tocObserver.observe(el);
      });
    }
  }

  function renderPager(sectionId) {
    els.docPager.innerHTML = '';
    var idx = state.sections.findIndex(function (s) { return s.id === sectionId; });
    if (idx === -1) return;

    var prev = idx > 0 ? state.sections[idx - 1] : null;
    var next = idx < state.sections.length - 1 ? state.sections[idx + 1] : null;

    if (prev) {
      var prevLink = document.createElement('a');
      prevLink.href = '#' + encodeURIComponent(prev.id);
      prevLink.className = 'pager-link pager-link-prev';

      var prevLabel = document.createElement('span');
      prevLabel.className = 'pager-label';
      prevLabel.textContent = 'Previous';

      var prevTitle = document.createElement('span');
      prevTitle.className = 'pager-title';
      prevTitle.textContent = prev.title;

      prevLink.appendChild(prevLabel);
      prevLink.appendChild(prevTitle);
      els.docPager.appendChild(prevLink);
    }

    if (next) {
      var nextLink = document.createElement('a');
      nextLink.href = '#' + encodeURIComponent(next.id);
      nextLink.className = 'pager-link pager-link-next';

      var nextLabel = document.createElement('span');
      nextLabel.className = 'pager-label';
      nextLabel.textContent = 'Next';

      var nextTitle = document.createElement('span');
      nextTitle.className = 'pager-title';
      nextTitle.textContent = next.title;

      nextLink.appendChild(nextLabel);
      nextLink.appendChild(nextTitle);
      els.docPager.appendChild(nextLink);
    }
  }

  function renderSection(sectionId, scrollToTop) {
    var section = state.sections.find(function (s) { return s.id === sectionId; });
    if (!section) {
      section = state.sections[0];
    }
    if (!section) {
      showError('No documentation sections were found in data/docs.js.');
      return;
    }

    state.activeSectionId = section.id;
    document.title = section.title + ' — Synapse Framework Docs';

    els.docGroup.textContent = section.group || 'Documentation';
    els.docTitle.textContent = section.title || '';
    els.docSummary.textContent = section.summary || '';
    els.docSummary.hidden = !section.summary;

    els.docBody.innerHTML = '';
    var headings = [];
    var usedIds = Object.create(null);

    (section.blocks || []).forEach(function (block) {
      if (!block || !block.type) return;

      if (block.type === 'p') {
        var p = document.createElement('p');
        p.className = 'doc-p';
        p.textContent = block.text || '';
        els.docBody.appendChild(p);
      } else if (block.type === 'h2') {
        var baseId = 'h-' + slugify(block.text);
        var uniqueId = baseId;
        var counter = 2;
        while (usedIds[uniqueId]) {
          uniqueId = baseId + '-' + counter++;
        }
        usedIds[uniqueId] = true;

        var h2 = document.createElement('h2');
        h2.id = uniqueId;
        h2.className = 'doc-h2';
        h2.textContent = block.text || '';
        els.docBody.appendChild(h2);
        headings.push({ id: uniqueId, text: block.text || '' });
      } else if (block.type === 'callout') {
        els.docBody.appendChild(renderCalloutBlock(block));
      } else if (block.type === 'code') {
        els.docBody.appendChild(renderCodeBlock(block));
      } else if (block.type === 'table') {
        els.docBody.appendChild(renderTableBlock(block));
      } else if (block.type === 'list') {
        var ul = document.createElement('ul');
        ul.className = 'doc-list';
        (block.items || []).forEach(function (item) {
          var li = document.createElement('li');
          li.textContent = item;
          ul.appendChild(li);
        });
        els.docBody.appendChild(ul);
      }
    });

    showView('article');
    renderSidebar();
    renderToc(headings);
    renderPager(section.id);

    if (scrollToTop !== false) {
      window.scrollTo({ top: 0, behavior: 'auto' });
    }
  }

  /* ========================================================================
     Routing & Initialization
     ======================================================================== */

  function getSectionIdFromHash() {
    var raw = window.location.hash.replace(/^#/, '');
    if (!raw) return null;
    try {
      return decodeURIComponent(raw);
    } catch (e) {
      return raw;
    }
  }

  function handleRouteChange() {
    if (state.sections.length === 0) return;
    var targetId = getSectionIdFromHash();
    var target = state.sections.find(function (s) { return s.id === targetId; }) || state.sections[0];
    renderSection(target.id, true);
  }

  function initializeFromGlobal() {
    var payload = window.SYNAPSE_DOCS;
    if (!payload || !Array.isArray(payload.sections) || payload.sections.length === 0) {
      showError('The documentation payload (data/docs.js) failed to load or contains no sections.');
      return false;
    }

    var sections = payload.sections.slice();
    if (window.SYNAPSE_CHANGELOG && window.SYNAPSE_CHANGELOG.id) {
      sections = sections.filter(function (s) { return s.id !== window.SYNAPSE_CHANGELOG.id; });
      sections.push(window.SYNAPSE_CHANGELOG);
    }

    state.docs = payload;
    state.sections = sections;
    state.filteredSections = sections.slice();

    els.brandLink.href = '#' + encodeURIComponent(state.sections[0].id);
    handleRouteChange();
    return true;
  }

  function retryLoadDocs() {
    showView('loading');
    els.retryLoadBtn.disabled = true;

    var script = document.createElement('script');
    script.src = 'data/docs.js?retry=' + Date.now();
    script.onload = function () {
      els.retryLoadBtn.disabled = false;
      initializeFromGlobal();
    };
    script.onerror = function () {
      els.retryLoadBtn.disabled = false;
      showError('Could not load data/docs.js. Check that the file exists and try again.');
    };
    document.body.appendChild(script);
  }

  /* ========================================================================
     Event Bindings
     ======================================================================== */

  function bindEvents() {
    syncThemeButton();
    els.themeToggleBtn.addEventListener('click', toggleTheme);

    els.mobileMenuBtn.addEventListener('click', function () {
      setDrawerOpen(true);
    });
    els.mobileCloseBtn.addEventListener('click', function () {
      setDrawerOpen(false);
    });
    els.drawerBackdrop.addEventListener('click', function () {
      setDrawerOpen(false);
    });

    els.searchInput.addEventListener('input', function (e) {
      applySearch(e.target.value);
    });
    els.searchClearBtn.addEventListener('click', clearSearch);
    els.emptyClearBtn.addEventListener('click', clearSearch);
    els.retryLoadBtn.addEventListener('click', retryLoadDocs);

    window.addEventListener('hashchange', handleRouteChange);

    document.addEventListener('keydown', function (e) {
      var tag = document.activeElement ? document.activeElement.tagName : '';
      var isTyping = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT';

      if (e.key === '/' && !isTyping && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        els.searchInput.focus();
        els.searchInput.select();
      } else if (e.key === 'Escape') {
        if (els.sidebar.classList.contains('is-open')) {
          setDrawerOpen(false);
        } else if (document.activeElement === els.searchInput) {
          if (els.searchInput.value) {
            clearSearch();
          }
          els.searchInput.blur();
        }
      }
    });
  }

  bindEvents();
  initializeFromGlobal();
})();

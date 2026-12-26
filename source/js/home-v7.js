// Homepage v7 (2026-12-22) — isolated experiment, homepage only.
// Adds body.home-v7 (all home-v7.css is scoped under it), injects the
// hero, the "最新文章" list head and the mobile tab bar. Idempotent and
// PJAX-aware: re-runs on pjax:complete, removes everything off-home.
// Rollback: remove the inject lines in _config.butterfly.yml.
(function () {
  function isHome () {
    var p = location.pathname
    return p === '/' || p === '/index.html'
  }

  var ICONS = {
    home: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 11l8-7 8 7v9H4z"/></svg>',
    book: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3v18M10 3v18M14 5l4 16"/></svg>',
    archive: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="4"/><path d="M5 9v11h14V9M10 13h4"/></svg>',
    search: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>'
  }

  function buildHero () {
    if (document.querySelector('.v7-hero')) return
    var main = document.getElementById('content-inner')
    if (!main || !main.parentNode) return
    var hero = document.createElement('section')
    hero.className = 'v7-hero'
    hero.innerHTML =
      '<div class="v7-hero-inner">' +
      '<p class="v7-hero-site">Adh1cu 的博客</p>' +
      '<h1>自由派，教育改革者，<br>阅历复杂。</h1>' +
      '<p class="v7-hero-bio">各种东西都略懂一二。写社会、写技术，也写不肯沉默的事。</p>' +
      '</div>'
    main.parentNode.insertBefore(hero, main)
  }

  function buildListHead () {
    var recent = document.getElementById('recent-posts')
    if (!recent || recent.querySelector('.v7-list-head')) return
    var head = document.createElement('div')
    head.className = 'v7-list-head'
    head.innerHTML = '<h2>最新文章</h2><a href="/archives/">全部 54 篇</a>'
    recent.insertBefore(head, recent.firstChild)
  }

  function buildTabbar () {
    if (document.querySelector('.v7-tabbar')) return
    var nav = document.createElement('nav')
    nav.className = 'v7-tabbar'
    nav.setAttribute('aria-label', '主导航')
    nav.innerHTML =
      '<a class="v7-tab on" href="/" aria-current="page">' + ICONS.home + '首页</a>' +
      '<a class="v7-tab" href="/books/">' + ICONS.book + '书架</a>' +
      '<a class="v7-tab" href="/archives/">' + ICONS.archive + '归档</a>' +
      '<button type="button" class="v7-tab v7-tab-search">' + ICONS.search + '搜索</button>'
    nav.querySelector('.v7-tab-search').addEventListener('click', function () {
      // Trigger Butterfly's own local-search dialog.
      var btn = document.querySelector('#search-button .search') ||
        document.getElementById('search-button')
      if (btn) btn.click()
    })
    document.body.appendChild(nav)
  }

  // Tidy each row's meta: date as MM-DD, at most two tags.
  function tidyMeta () {
    document.querySelectorAll('#recent-posts .recent-post-item').forEach(function (item) {
      if (item.dataset.v7) return
      item.dataset.v7 = '1'
      var time = item.querySelector('.post-meta-date time')
      if (time) time.textContent = time.textContent.trim().replace(/^\d{4}-/, '')
      var tags = item.querySelectorAll('.article-meta__tags')
      tags.forEach(function (tag, i) {
        if (i < 2) return
        var sep = tag.previousElementSibling
        if (sep && sep.classList.contains('article-meta-link')) sep.remove()
        tag.remove()
      })
      var img = item.querySelector('.post_cover img')
      if (img) {
        // Theme lazyload swaps data-lazy-src in via its own observer;
        // promote it here and let native lazy loading do the deferring,
        // so covers show even if the theme script hiccups.
        if (img.dataset.lazySrc) {
          img.src = img.dataset.lazySrc
          img.removeAttribute('data-lazy-src')
        }
        if (!img.getAttribute('loading')) img.setAttribute('loading', 'lazy')
      }
    })
  }

  function bindPjaxLinks () {
    if (window.pjax && window.pjax.refresh) {
      window.pjax.refresh()
    } else {
      setTimeout(function () {
        if (window.pjax && window.pjax.refresh) window.pjax.refresh()
      }, 100)
    }
  }

  function teardown () {
    document.body.classList.remove('home-v7')
    var tabbar = document.querySelector('.v7-tabbar')
    if (tabbar) tabbar.remove()
    var hero = document.querySelector('.v7-hero')
    if (hero) hero.remove()
  }

  function init () {
    if (!isHome()) {
      teardown()
      return
    }
    document.body.classList.add('home-v7')
    buildHero()
    buildListHead()
    buildTabbar()
    tidyMeta()
    bindPjaxLinks()
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init)
  } else {
    init()
  }
  document.addEventListener('pjax:complete', init)
})()

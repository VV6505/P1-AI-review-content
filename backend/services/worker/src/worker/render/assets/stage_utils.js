/**
 * StageUtils — Tiện ích dùng chung cho toàn bộ HTML Stage / Modular Scene của CodeCast AI.
 *
 * 1. fitText(rootEl): Tự động co font-size (binary search) khi scrollWidth > clientWidth
 *    hoặc scrollHeight > clientHeight, có memoization theo (nội dung + kích thước khung)
 *    để chỉ đo layout ĐÚNG 1 LẦN ở frame đầu của cảnh — frame 1..N áp thẳng trong O(1).
 * 2. freezeCssAnimations(rootEl): Chặn hoàn toàn CSS animation `infinite` hoặc tự chạy
 *    theo thời gian thực để bảo đảm Deterministic Timing 100%.
 */
(() => {
  const FIT_CACHE = new Map();
  const MAX_CACHE = 512;

  function isOverflowing(el) {
    const cs = window.getComputedStyle(el);
    const wOver = el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 4;
    // Chỉ kiểm tra tràn chiều cao khi phần tử thực sự có ràng buộc chiều cao/cắt overflow;
    // tránh co nhầm tiêu đề tiếng Việt (dấu mũ/dấu nặng làm scrollHeight > clientHeight vài px).
    const constrainsH =
      (cs.overflowY && cs.overflowY !== 'visible') ||
      (cs.maxHeight && cs.maxHeight !== 'none');
    const hOver = constrainsH && el.clientHeight > 0 && el.scrollHeight > el.clientHeight + Math.max(4, parseFloat(cs.fontSize) * 0.25);
    return wOver || hOver;
  }

  function cacheSet(key, val) {
    if (FIT_CACHE.size >= MAX_CACHE) {
      FIT_CACHE.clear();
    }
    FIT_CACHE.set(key, val);
  }

  function fitElement(el, opts = {}) {
    if (!el || el.nodeType !== 1) return false;
    const text = (el.textContent || '').trim();
    if (!text) return false;

    const minPx = Number(el.dataset.fitMin || opts.minPx || 14);
    const maxLines = Number(el.dataset.fitMaxLines || opts.maxLines || 0);
    const inlineSize = el.style.fontSize || '';
    const cacheKey = `${el.tagName}|${inlineSize}|${el.clientWidth}|${el.clientHeight}|${maxLines}|${minPx}|${text}`;

    // Nhánh siêu nhanh O(1) cho frame 1..N: không gọi getComputedStyle / scrollWidth lặp lại!
    if (FIT_CACHE.has(cacheKey)) {
      const cached = FIT_CACHE.get(cacheKey);
      if (cached && cached !== 'ok') {
        el.style.fontSize = cached;
        return true;
      }
      return false;
    }

    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return false;
    if (el.clientWidth === 0 && el.clientHeight === 0) return false;

    const currentPx = parseFloat(style.fontSize);
    if (!Number.isFinite(currentPx) || currentPx <= minPx) {
      cacheSet(cacheKey, 'ok');
      return false;
    }

    const checkOver = () => {
      if (isOverflowing(el)) return true;
      if (maxLines > 0) {
        const csNow = window.getComputedStyle(el);
        const lh =
          parseFloat(csNow.lineHeight) ||
          parseFloat(el.style.fontSize || currentPx) * 1.2;
        const glyphAllowance = Math.max(4, parseFloat(window.getComputedStyle(el).fontSize) * 0.25);
        if (lh > 0 && el.scrollHeight > lh * maxLines + glyphAllowance) return true;
      }
      return false;
    };

    if (!checkOver()) {
      cacheSet(cacheKey, 'ok');
      return false;
    }

    let lo = minPx;
    let hi = currentPx;
    let best = minPx;
    for (let iter = 0; iter < 8; iter += 1) {
      const mid = (lo + hi) * 0.5;
      el.style.fontSize = `${mid.toFixed(1)}px`;
      if (checkOver()) {
        hi = mid;
      } else {
        best = mid;
        lo = mid;
      }
    }
    const finalPx = `${Math.max(minPx, best - 0.5).toFixed(1)}px`;
    el.style.fontSize = finalPx;
    cacheSet(cacheKey, finalPx);
    return true;
  }

  function fitText(rootEl, opts = {}) {
    const root = rootEl || document.getElementById('stage') || document.body;
    if (!root) return 0;
    let adjusted = 0;

    // 1. Ưu tiên mọi phần tử gắn tường minh [data-fit-text]
    const explicit = root.querySelectorAll('[data-fit-text]');
    for (let i = 0; i < explicit.length; i += 1) {
      if (fitElement(explicit[i], opts)) adjusted += 1;
    }

    // 2. Quét dự phòng chỉ các thẻ tiêu đề/đoạn text đủ dài (tránh đo vô ích các nhãn 2–3 ký tự)
    const candidates = root.querySelectorAll('h1, h2, h3, p');
    for (let i = 0; i < candidates.length; i += 1) {
      const el = candidates[i];
      if (el.hasAttribute('data-fit-text') || el.hasAttribute('data-no-fit')) continue;
      const txt = (el.textContent || '').trim();
      if (txt.length < 14) continue;
      if (fitElement(el, opts)) adjusted += 1;
    }

    return adjusted;
  }

  function freezeCssAnimations(rootEl) {
    const root = rootEl || document.documentElement;
    if (!root) return;
    if (!document.getElementById('__stage_deterministic_guard')) {
      const st = document.createElement('style');
      st.id = '__stage_deterministic_guard';
      st.textContent = `
        *, *::before, *::after {
          animation-iteration-count: 1 !important;
          animation-play-state: paused !important;
          transition: none !important;
        }
      `;
      document.head.appendChild(st);
    }
  }

  window.StageUtils = {
    fitText,
    fitElement,
    freezeCssAnimations,
  };
})();

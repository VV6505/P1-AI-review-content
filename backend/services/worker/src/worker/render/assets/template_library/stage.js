/*
 * stage.js — keo (glue) giữa `scene_renderer.py` và thư viện template (base.css, motion.css, preset,
 * layout, runtime.js).
 *
 * Giao ước của scene_renderer: trang định nghĩa `window.initScript(payload)` rồi gọi
 * `await window.setTime(t)` cho từng khung (t = chỉ số khung toàn video / fps).
 *
 * Mọi chuyển động của layout là CSS animation. `StageUtils.freezeCssAnimations()` đã đặt chúng ở
 * trạng thái paused, nên ở đây chỉ cần tua: `animation.currentTime = (t - scene_start) * 1000`.
 * Cùng đầu vào → cùng khung hình (không requestAnimationFrame, không setTimeout, không Math.random).
 *
 * payload:
 *   scene_start_s   mốc bắt đầu cảnh trên timeline toàn video
 *   captions        [{s, e, text}] thời gian tính từ đầu cảnh; chỉ một dòng hiện tại mỗi lúc
 *   clip            {base, count, fps} khi cảnh có clip thao tác: khung ảnh `base + NNNN.jpg`
 */
(function () {
  "use strict";

  var payload = null;
  var animations = [];
  var capEl = null;
  var capSpan = null;
  var clipImg = null;
  var lastFrame = -1;
  var lastCap = -2;

  function pad(n) {
    var s = String(n);
    while (s.length < 4) s = "0" + s;
    return s;
  }

  function activeCaption(local) {
    var caps = (payload && payload.captions) || [];
    for (var i = 0; i < caps.length; i += 1) {
      if (local >= caps[i].s && local < caps[i].e) return i;
    }
    return -1;
  }

  window.initScript = function (p) {
    payload = p || {};
    capEl = document.getElementById("cap");
    capSpan = capEl ? capEl.querySelector("span") : null;
    clipImg = document.querySelector("img[data-clip-frames]");
    animations = document.getAnimations();
    animations.forEach(function (a) {
      a.pause();
    });
    return window.setTime(Number(payload.scene_start_s || 0));
  };

  window.setTime = async function (t) {
    if (!payload) return;
    var local = Math.max(0, t - Number(payload.scene_start_s || 0));
    var ms = local * 1000;
    for (var i = 0; i < animations.length; i += 1) {
      animations[i].currentTime = ms;
    }

    if (capEl && capSpan) {
      var idx = activeCaption(local);
      if (idx !== lastCap) {
        lastCap = idx;
        capEl.style.visibility = idx < 0 ? "hidden" : "visible";
        capSpan.textContent = idx < 0 ? "" : payload.captions[idx].text;
      }
    }

    var clip = payload.clip;
    if (clipImg && clip && clip.count > 0) {
      var frame = Math.min(clip.count - 1, Math.floor(local * clip.fps));
      if (frame !== lastFrame) {
        lastFrame = frame;
        clipImg.setAttribute("src", clip.base + pad(frame + 1) + ".jpg");
        try {
          await clipImg.decode();
        } catch (e) {
          /* khung lỗi: giữ khung trước, QA ở Python sẽ báo nếu thiếu file */
        }
      }
    }
  };
})();

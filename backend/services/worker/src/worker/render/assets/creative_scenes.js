/* Original CodeCast scenes. Pure timeline functions: no timers, network or CSS animations. */
window.CreativeScenes = (() => {
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const clamp = v => Math.max(0, Math.min(1, v));
  const ease = v => 1 - Math.pow(1 - clamp(v), 3);
  const image = (url, style = '') => url ? `<img src="${esc(url)}" style="width:100%;height:100%;object-fit:contain;${style}"/>` : `<div style="height:100%;display:grid;place-content:center;opacity:.4">Chưa có tư liệu</div>`;
  const text = (value, size = 72, extra = '') => `<div style="font-size:${size}px;line-height:1.25;overflow-wrap:anywhere;${extra}">${esc(value)}</div>`;
  const label = s => text(s, 23, 'text-transform:uppercase;letter-spacing:4px;opacity:.65');
  const panel = (html, style = '') => `<div style="background:var(--surface);border:1px solid var(--line);border-radius:26px;overflow:hidden;${style}">${html}</div>`;
  const renderers = {
    creative_bento(d, u, p) {
      const titles = (d.items || []).slice(0, 3);
      const intro = ease(u * 5);
      return `<div style="height:100%;padding:${p ? '160px 70px' : '75px 110px'};display:flex;flex-direction:column;gap:45px;">
        ${label(d.kicker)}${text(d.headline, p ? 76 : 82, `font-weight:800;max-width:1350px;transform:translateY(${35*(1-intro)}px);opacity:${intro}`)}
        <div style="flex:1;min-height:0;display:grid;grid-template-columns:${p ? '1fr 1fr' : '1fr 1fr 1fr'};grid-template-rows:${p ? '1.8fr 1fr 1fr' : '1fr 1fr 1fr'};gap:22px;">
          ${panel(image(d.image_url), `grid-column:span 2;grid-row:span ${p ? 1 : 3};padding:24px;transform:scale(${.9+.1*intro});box-shadow:0 25px 80px #0001`)}
          ${titles.map((item, i) => { const v = ease(u*5-i*.35-.4); return panel(`${label('0'+(i+1))}${text(item.title, p?36:38,'font-weight:700;margin-top:22px')}`,`padding:35px;background:${i===0?'var(--accent-color)':'var(--surface)'};color:${i===0?'var(--accent-ink)':'var(--ink)'};opacity:${v};transform:translateY(${60*(1-v)}px);${p&&i===2?'grid-column:span 2':''}`); }).join('')}
        </div>${text(d.subtitle, 26, 'color:var(--muted)')}
      </div>`;
    },
    creative_screen(d, u, p) {
      const pop = ease(u*9), zoom = 1 + .10 * ease(u);
      const words = String(d.headline || '').split(' '), count = Math.max(1, Math.ceil(u*words.length*2));
      return `<div style="height:100%;padding:${p?'145px 65px':'70px 100px'};display:flex;flex-direction:column;gap:35px;">
        <div style="display:flex;justify-content:space-between;align-items:center">${label(d.kicker)}<span style="background:var(--ink);color:var(--bg);padding:12px 22px;border-radius:50px;font-size:23px">${esc(d.step)}</span></div>
        ${text(words.map((w,i)=>i<count?w:'').join(' '), p?78:76,`font-weight:900;min-height:${p?210:105}px;transform:scale(${.94+.06*pop});transform-origin:left center`)}
        <div style="position:relative;flex:1;min-height:0;background:var(--surface);border:5px solid var(--ink);border-radius:30px;overflow:hidden;box-shadow:18px 18px 0 var(--ink)">
          <div style="position:absolute;inset:24px;transform:scale(${zoom});transform-origin:${35+20*u}% 45%">${image(d.image_url)}</div>
          <svg width="85" height="110" viewBox="0 0 85 110" style="position:absolute;left:${25+30*ease(u)}%;top:${35+12*Math.sin(u*Math.PI)}%;filter:drop-shadow(4px 8px 2px #0004)"><path d="M5 3L69 65L41 68L30 100Z" fill="var(--accent-color)" stroke="var(--ink)" stroke-width="6"/></svg>
        </div><div style="margin-top:20px;background:var(--ink);height:8px;border-radius:20px"><div style="height:100%;width:${100*u}%;background:var(--accent-color)"></div></div>
        ${text(d.subtitle, 28,'font-weight:600')}
      </div>`;
    },
    creative_cinema(d, u, p) {
      const v = ease(u*3), sweep = -40+180*u;
      return `<div style="height:100%;background:#070914;color:#f6f4ff;position:relative;overflow:hidden;">
        <div style="position:absolute;inset:-30%;background:radial-gradient(ellipse at ${sweep}% 35%,#8173ff60,transparent 40%);transform:rotate(-25deg)"></div>
        <div style="position:absolute;inset:${p?'190px 90px':'90px 130px'};display:flex;flex-direction:column;align-items:center;text-align:center;gap:35px;">
          ${label(d.kicker)}${text(d.headline,p?88:100,`font-weight:500;letter-spacing:${10*(1-v)-2}px;opacity:${v};transform:translateY(${40*(1-v)}px)`)}
          <div style="flex:1;min-height:0;width:100%;perspective:1800px;display:flex;align-items:center"><div style="width:100%;height:90%;border-radius:28px;background:#18182d;box-shadow:0 0 90px #8773ff40;border:1px solid #ffffff30;transform:rotateX(${14*(1-v)}deg) rotateY(${-8+12*u}deg) scale(${.85+.15*v});overflow:hidden;padding:18px">${image(d.image_url)}</div></div>
          ${text(d.subtitle,p?32:30,'max-width:1200px;color:#b7b2cd')}
          <div style="width:130px;height:2px;background:#a999ff;opacity:${v}"></div>
        </div><div style="position:absolute;top:0;height:45px;width:100%;background:#000"></div><div style="position:absolute;bottom:0;height:45px;width:100%;background:#000"></div>
      </div>`;
    },
    creative_compare(d, u, p) {
      const wipe = .08+.84*ease(Math.max(0,u-.12)/.75);
      return `<div style="height:100%;padding:${p?'170px 65px':'75px 110px'};display:flex;flex-direction:column;gap:40px;">
        ${label(d.kicker)}${text(d.headline,p?76:80,'font-weight:800')}
        <div style="position:relative;flex:1;min-height:0;border:2px solid var(--line);background:var(--surface);border-radius:28px;overflow:hidden;">
          <div style="position:absolute;inset:22px;">${image(d.before_image_url)}</div>
          <div style="position:absolute;inset:0;background:var(--surface);clip-path:inset(0 ${100*(1-wipe)}% 0 0)"><div style="position:absolute;inset:22px">${image(d.after_image_url)}</div></div>
          <div style="position:absolute;left:${wipe*100}%;top:0;bottom:0;width:5px;background:var(--accent-color)"><div style="position:absolute;top:50%;left:-32px;background:var(--accent-color);color:var(--accent-ink);border-radius:50%;width:68px;height:68px;display:grid;place-items:center;font-size:32px">↔</div></div>
          <div style="position:absolute;bottom:24px;left:24px;padding:12px 22px;background:var(--accent-color);color:var(--accent-ink);border-radius:15px;font-size:25px">Sau</div>
          <div style="position:absolute;bottom:24px;right:24px;padding:12px 22px;background:var(--ink);color:var(--bg);border-radius:15px;font-size:25px">Trước</div>
        </div>${text(d.subtitle,28,'color:var(--muted)')}
      </div>`;
    },
    creative_editorial(d, u, p) {
      const v = ease(u*2.3);
      return `<div style="height:100%;padding:${p?'160px 90px':'85px 120px'};background:#f7f1e6;color:#302a25;display:flex;flex-direction:column;gap:40px;">
        <div style="display:flex;justify-content:space-between;border-bottom:1px solid #302a2540;padding-bottom:25px">${label(d.kicker)}${label(d.step)}</div>
        <div style="flex:1;min-height:0;display:grid;grid-template-columns:${p?'1fr':'1fr 1.4fr'};grid-template-rows:${p?'auto 1fr':'1fr'};gap:${p?45:80}px;align-items:center;">
          <div style="align-self:center;opacity:${v};transform:translateY(${25*(1-v)}px)">${text(d.headline,p?86:94,"font-family:Georgia,'Times New Roman',serif;font-weight:400;letter-spacing:-3px")}${text(d.subtitle,28,'margin-top:40px;max-width:750px;color:#74695e')}</div>
          <div style="height:${p?'100%':'86%'};min-height:0;overflow:hidden;border-radius:180px 0 0 0;background:#e7ded1;padding:35px;transform:translateY(${40*(1-v)}px)"><div style="width:100%;height:100%;transform:scale(${1.04-.04*u})">${image(d.image_url)}</div></div>
        </div>${text(d.domain,23,'letter-spacing:3px;text-transform:uppercase')}
      </div>`;
    },
    creative_prompt(d, u, p) {
      const typed = String(d.prompt_text || '').slice(0, Math.ceil(clamp(u/.45)*String(d.prompt_text||'').length));
      const reveal = ease((u-.42)/.4);
      return `<div style="height:100%;padding:${p?'160px 70px':'70px 110px'};display:flex;flex-direction:column;gap:35px;background:#091b20;color:#d6fff8;">
        ${label(d.kicker)}${text(d.headline,p?72:76,'font-weight:700')}
        <div style="display:grid;grid-template-columns:${p?'1fr':'1fr 1.3fr'};grid-template-rows:${p?'auto 1fr':'1fr'};gap:30px;flex:1;min-height:0;">
          <div style="border:1px solid #58dfcf50;border-radius:20px;padding:40px;align-self:${p?'start':'center'};background:#112c31;">${label('PROMPT')}${text('› '+typed+'▎',p?34:38,'font-family:monospace;margin-top:30px;min-height:140px')}${text('Nội dung do bạn cung cấp',20,'margin-top:30px;opacity:.6')}</div>
          <div style="position:relative;border:1px solid #58dfcf50;border-radius:20px;overflow:hidden;min-height:0;background:#10282d;">
            <div style="position:absolute;inset:28px;opacity:${reveal};transform:translateY(${55*(1-reveal)}px) scale(${.92+.08*reveal})">${image(d.image_url)}</div>
            <div style="position:absolute;bottom:25px;left:25px;background:#58dfcf;color:#092024;padding:12px 22px;border-radius:10px;font-size:23px;opacity:${reveal}">KẾT QUẢ ĐƯỢC CHỌN</div>
          </div>
        </div>${text(d.subtitle,26,'opacity:.7')}
      </div>`;
    }
  };
  return { has: id => Boolean(renderers[id]), render: (id, data, u, portrait) => renderers[id](data,u,portrait) };
})();

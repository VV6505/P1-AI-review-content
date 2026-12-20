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
      const pop = ease(u * 6), cursor = ease(u * 1.7);
      const pulse = Math.sin(Math.PI * clamp((u - .42) / .34));
      return `<div style="height:100%;padding:${p?'150px 76px':'72px 130px'};display:flex;flex-direction:column;gap:30px;background:radial-gradient(#18201235 2px,transparent 2px) 0 0/22px 22px,var(--accent-color);color:#162110">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:28px">${label(d.kicker)}<span style="flex:none;background:#162110;color:#fff;padding:12px 22px;border-radius:50px;font:700 23px monospace">${esc(d.step)}</span></div>
        ${text(d.headline, p?94:94,`font-weight:950;line-height:1.06;letter-spacing:-.045em;transform:translateY(${22*(1-pop)}px);opacity:${.25+.75*pop}`)}
        <div style="position:relative;flex:1;min-height:0;background:#182019;border:5px solid #162110;border-radius:28px;overflow:hidden;box-shadow:14px 14px 0 #162110;transform:translateY(${32*(1-pop)}px)">
          <div style="position:absolute;inset:0 0 auto;z-index:1;height:50px;background:#182019;display:flex;gap:10px;align-items:center;padding:0 22px"><i style="width:12px;height:12px;border-radius:50%;background:var(--accent-color)"></i><i style="width:12px;height:12px;border-radius:50%;background:#f6fff164"></i><i style="width:12px;height:12px;border-radius:50%;background:#f6fff164"></i></div>
          <div style="position:absolute;inset:50px 0 0;transform:scale(${1+.1*cursor});transform-origin:58% 50%">${image(d.image_url)}</div>
          <div style="position:absolute;left:${33+34*cursor}%;top:${55-19*cursor}%;z-index:2">
            <span style="position:absolute;inset:-27px auto auto -27px;width:60px;height:60px;border:5px solid var(--accent-color);border-radius:50%;transform:scale(${1+1.65*pulse});opacity:${pulse}"></span>
            <svg width="64" height="80" viewBox="0 0 85 110" style="filter:drop-shadow(3px 5px 2px #0008)"><path d="M5 3L69 65L41 68L30 100Z" fill="var(--accent-color)" stroke="#162110" stroke-width="6"/></svg>
          </div>
        </div><div style="margin-top:14px;background:#16211038;height:7px;border-radius:20px"><div style="height:100%;width:${100*u}%;background:#162110"></div></div>
        ${text(d.subtitle, 28,'font-weight:600')}
      </div>`;
    },
    creative_cinema(d, u, p) {
      const v = ease(u * 3), sweep = -25 + 150 * u;
      return `<div style="height:100%;background:#080518;color:#f7f5ff;position:relative;overflow:hidden">
        <div style="position:absolute;inset:${p?'280px -40px 380px':'70px 95px 110px'};transform:scale(${.94+.12*u});opacity:${.35+.65*v}">${image(d.image_url)}</div>
        <div style="position:absolute;inset:0;background:linear-gradient(180deg,#080518 0%,#08051800 25%,#08051800 55%,#080518ed 86%,#080518 100%),radial-gradient(ellipse at ${sweep}% 42%,#9174ff25,transparent 38%)"></div>
        <div style="position:absolute;inset:${p?'156px 74px':'88px 128px'};display:flex;flex-direction:column;justify-content:space-between;text-align:center;align-items:center">
          ${label(d.kicker)}
          <div style="width:100%;transform:translateY(${40*(1-v)}px);opacity:${v};text-shadow:0 4px 35px #080518">
            <div style="width:92px;height:3px;margin:0 auto 24px;background:#b7a7ff"></div>
            ${text(d.headline,p?100:124,`font-weight:650;line-height:1.06;letter-spacing:${6*(1-v)-4}px`)}
            ${text(d.subtitle,p?32:29,'margin-top:22px;color:#d2cce9')}
          </div>
        </div>
      </div>`;
    },
    creative_compare(d, u, p) {
      const slide = clamp((u - .08) / .84);
      const wipe = 82 - 64 * slide * slide * (3 - 2 * slide);
      return `<div style="height:100%;padding:${p?'152px 72px':'82px 120px'};display:grid;grid-template-columns:${p?'minmax(0,1fr)':'minmax(0, .75fr) minmax(0, 1.4fr)'};align-content:center;align-items:center;gap:${p?60:68}px;background:radial-gradient(ellipse at 70% 72%,#1c493a,#0b221e 72%);color:#edfff8">
        <div>
          ${label(d.kicker)}
          ${text(d.headline,p?94:112,'margin-top:24px;font-weight:850;line-height:1.08;letter-spacing:-.04em')}
          ${text(d.subtitle,31,'margin-top:28px;color:#b7d8cd')}
        </div>
        <div style="position:relative;aspect-ratio:4/3;width:100%;border:2px solid #bcecd54f;background:#102e28;border-radius:28px;overflow:hidden;box-shadow:0 28px 100px #071a14a0">
          <div style="position:absolute;inset:0">${image(d.before_image_url)}</div>
          <div style="position:absolute;inset:0;background:#102e28;clip-path:inset(0 0 0 ${wipe}%)">${image(d.after_image_url)}</div>
          <div style="position:absolute;inset:0;background:linear-gradient(0deg,#07120d80,transparent 28%)"></div>
          <div style="position:absolute;left:${wipe}%;top:0;bottom:0;width:4px;background:#c7ffe5"><div style="position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);background:#c7ffe5;color:#122f25;border-radius:50%;width:62px;height:62px;display:grid;place-items:center;font-size:34px">↔</div></div>
          <div style="position:absolute;bottom:24px;left:24px;padding:12px 24px;background:#132724eb;color:#fff;border-radius:999px;font-size:27px;font-weight:700">Trước</div>
          <div style="position:absolute;bottom:24px;right:24px;padding:12px 24px;background:#c7ffe5;color:#122f25;border-radius:999px;font-size:27px;font-weight:700">Sau</div>
        </div>
      </div>`;
    },
    creative_editorial(d, u, p) {
      const v = ease(u*2.3);
      return `<div style="height:100%;padding:${p?'160px 90px':'85px 120px'};background:#f7f1e6;color:#302a25;display:flex;flex-direction:column;gap:40px;">
        <div style="display:flex;justify-content:space-between;border-bottom:1px solid #302a2540;padding-bottom:25px">${label(d.kicker)}${label(d.step)}</div>
        <div style="flex:1;min-height:0;display:grid;grid-template-columns:${p?'1fr':'minmax(0, 1fr) minmax(0, 1.65fr)'};grid-template-rows:${p?'auto minmax(0, 1fr)':'minmax(0, 1fr)'};gap:${p?50:64}px;align-items:center">
          <div style="align-self:center;opacity:${v};transform:translateY(${25*(1-v)}px)"><div style="width:70px;height:3px;background:#9a583d;margin-bottom:32px"></div>${text(d.headline,p?104:120,"font-family:Georgia,'Times New Roman',serif;font-weight:400;line-height:1.04;letter-spacing:-.045em")}${text(d.subtitle,31,'margin-top:30px;max-width:640px;color:#74695e')}</div>
          <div style="position:relative;height:100%;min-height:0;overflow:hidden;border-radius:${p?'130px 4px 4px 4px':'160px 4px 4px 4px'};background:#e7ded1;transform:translateY(${40*(1-v)}px)">
            <div style="position:absolute;inset:0;transform:scale(${1.035-.035*u})">${image(d.image_url)}</div>
          </div>
        </div>${text(d.domain,23,'letter-spacing:3px;text-transform:uppercase')}
      </div>`;
    },
    creative_prompt(d, u, p) {
      const typed = String(d.prompt_text || '').slice(0, Math.ceil(clamp(u/.45)*String(d.prompt_text||'').length));
      const reveal = ease((u-.4)/.42);
      return `<div style="height:100%;padding:${p?'160px 70px':'70px 110px'};display:flex;flex-direction:column;gap:35px;background:#091b20;color:#d6fff8;">
        ${label(d.kicker)}${text(d.headline,p?72:76,'font-weight:700')}
        <div style="display:grid;grid-template-columns:${p?'1fr':'1fr 1.3fr'};grid-template-rows:${p?'auto 1fr':'1fr'};gap:30px;flex:1;min-height:0;">
          <div style="border:1px solid #58dfcf70;border-radius:20px;padding:${p?'30px 36px':'36px'};align-self:${p?'start':'center'};background:#112c31;box-shadow:0 20px 60px #02090d55">
            <div style="display:flex;gap:12px;align-items:center;padding-bottom:20px;border-bottom:1px solid #58dfcf35"><span style="width:10px;height:10px;background:#58dfcf;border-radius:50%"></span>${label('Prompt')}</div>
            ${text('› '+typed+'▎',p?32:36,'font-family:monospace;margin-top:24px;min-height:140px;color:#e5fff9')}
          </div>
          <div style="position:relative;border:1px solid #58dfcf70;border-radius:20px;overflow:hidden;min-height:0;background:#10282d;box-shadow:0 20px 60px #02090d55">
            <div style="position:absolute;inset:0;opacity:${reveal};clip-path:inset(0 0 ${100*(1-reveal)}% 0);transform:scale(${1.06-.06*reveal})">${image(d.image_url)}</div>
            <div style="position:absolute;left:0;right:0;top:${100*reveal}%;height:3px;background:#58dfcf;box-shadow:0 0 22px #58dfcf;opacity:${Math.sin(reveal*Math.PI)}"></div>
            <div style="position:absolute;bottom:22px;left:22px;background:#58dfcf;color:#092024;padding:12px 20px;border-radius:999px;font-size:24px;font-weight:750;opacity:${reveal}">Kết quả đã chọn</div>
          </div>
        </div>${text(d.subtitle,26,'opacity:.7')}
      </div>`;
    }
  };
  return { has: id => Boolean(renderers[id]), render: (id, data, u, portrait) => renderers[id](data,u,portrait) };
})();

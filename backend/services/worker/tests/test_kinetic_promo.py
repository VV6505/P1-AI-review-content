"""Unit tests cho template `kinetic-promo` và bộ SFX/BGM cường điệu."""

from __future__ import annotations

import json
from pathlib import Path

from worker.render.ffmpeg import PRO_TEMPLATES, SUPPORTED_TEMPLATES, TEMPLATE_DEFAULT_BGM_PRESET
from worker.render.kinetic_promo import (
    STAGE_HTML_PATH,
    _parse_custom_kinetic_script,
    _plan_kinetic_sfx_events,
    build_kinetic_scenes_from_p1_script,
)
from worker.render.modular_saas import (
    MODULAR_STAGE_HTML,
    _parse_custom_modular_script,
    _plan_modular_sfx_events,
    build_modular_scenes_from_p1,
)
from worker.render.sfx import (
    normalize_bgm_preset,
    normalize_sfx_preset,
    resolve_bgm_path,
)


def test_modular_saas_registered_music_only_and_sfx() -> None:
    assert "modular-saas" in PRO_TEMPLATES
    assert "modular-saas" in SUPPORTED_TEMPLATES
    assert TEMPLATE_DEFAULT_BGM_PRESET["modular-saas"] == "minimal-tech"
    assert MODULAR_STAGE_HTML.is_file()
    assert normalize_bgm_preset("minimal-tech") == "minimal-tech"
    assert normalize_sfx_preset("ui-minimal") == "ui-minimal"
    bgm = resolve_bgm_path("minimal-tech")
    assert bgm is not None and bgm.is_file()

    scenes = build_modular_scenes_from_p1(
        {"scenes": [{"scene_id": "s1", "narration_segments": [{"text": "Tự động hóa video AI."}]}]},
        {"product_name": "Reviewlab", "website_url": "https://reviewlab.app"},
        [],
    )
    assert len(scenes) == 11
    timeline = []
    cur = 0.0
    for sc in scenes:
        d = float(sc["duration_s"])
        timeline.append({"id": sc["id"], "type": sc["type"], "start": cur, "end": cur + d})
        cur += d
    events = _plan_modular_sfx_events(timeline, "ui-minimal")
    kinds = {ev.kind for ev in events}
    assert {"key_tick", "click", "pop", "whoosh", "ripple_bloom", "cta_chime"} <= kinds
    parsed = _parse_custom_modular_script(json.dumps({"scenes": scenes[:3]}))
    assert parsed is not None and len(parsed["scenes"]) == 3


def test_modular_saas_maps_crawled_script_and_pkb_across_all_scenes() -> None:
    script = {
        "audience": "người xem phổ thông",
        "concept": {"title": "Todoist: ghi việc bằng câu nói, nhìn rõ tuần trong lịch"},
        "hook": {"text": "Việc ngổn ngang, bạn ghi lại kiểu gì?", "type": "pain"},
        "cta": {
            "text": "Xem thêm thông tin về Todoist tại todoist.com.",
            "destination": "https://www.todoist.com",
        },
        "scenes": [
            {
                "scene_id": "s01",
                "role": "hook",
                "narration_segments": [
                    {"text": "Việc ngổn ngang, bạn ghi lại kiểu gì?"},
                    {"text": "Todoist cho nhập việc bằng ngôn ngữ tự nhiên, ngay lúc bạn nghĩ ra."},
                ],
                "claims": [
                    {"text": "Todoist cho nhập và sắp xếp công việc bằng ngôn ngữ tự nhiên."}
                ],
            },
            {
                "scene_id": "s02",
                "role": "demo",
                "narration_segments": [
                    {"text": "Việc được xếp vào Today, Upcoming hoặc bộ lọc riêng."},
                    {"text": "Bạn đặt ngày, xem tuần trong lịch và tạo việc lặp lại."},
                ],
                "claims": [
                    {"text": "Sắp việc vào Today, Upcoming hoặc bộ lọc tùy chỉnh."},
                    {"text": "Đặt ngày đến hạn, xem tuần trong lịch và tạo việc lặp lại."},
                ],
            },
            {
                "scene_id": "s03",
                "role": "demo",
                "narration_segments": [
                    {"text": "Làm nhóm có không gian chung, tách khỏi việc cá nhân."},
                    {"text": "Todoist cũng có hơn 50 mẫu dựng sẵn cho dự án mới."},
                ],
                "claims": [{"text": "Không gian chung cho việc nhóm, tách biệt với việc cá nhân."}],
            },
            {
                "scene_id": "s04",
                "role": "proof",
                "narration_segments": [
                    {"text": "Bản miễn phí có 5 dự án cá nhân."},
                    {"text": "Gói Pro từ 5 đô mỗi tháng khi trả theo năm."},
                ],
                "claims": [
                    {
                        "text": "Gói Beginner miễn phí, có 5 dự án cá nhân.",
                        "stat_display": {
                            "value": "5",
                            "unit": "dự án",
                            "label": "Dự án cá nhân miễn phí",
                        },
                    },
                    {
                        "text": "Gói Pro giá 5 USD mỗi tháng.",
                        "stat_display": {
                            "value": "5",
                            "unit": "USD/tháng",
                            "label": "Giá gói Pro",
                        },
                    },
                ],
            },
            {
                "scene_id": "s05",
                "role": "cta",
                "narration_segments": [{"text": "Xem thêm thông tin về Todoist tại todoist.com."}],
                "claims": [],
            },
        ],
    }
    pkb = {
        "identity": {"name": {"value": "Todoist"}},
        "audiences": [{"segment": "Individuals"}, {"segment": "Teams"}, {"segment": "Businesses"}],
    }
    scenes = build_modular_scenes_from_p1(
        script,
        {"product_name": "Todoist", "website_url": "https://www.todoist.com", "pkb": pkb},
        [],
    )
    by_type = {sc["type"]: sc["data"] for sc in scenes}
    serialized = json.dumps(scenes, ensure_ascii=False)

    # Không còn câu boilerplate cũ của Reviewlab / video AI
    assert "biến ý tưởng thành video AI" not in serialized
    assert "Sức mạnh sản xuất chuẩn Studio" not in serialized
    assert "Là người xây sản phẩm" not in serialized
    assert "PHÂN TÍCH TỰ ĐỘNG" not in serialized

    # Nội dung thật của Todoist được ghép vào đầy đủ các cảnh
    assert "Việc ngổn ngang" in by_type["minimal_story"]["lines"][0]
    assert "Ghi việc bằng câu nói" in by_type["hero_modal"]["title"]
    assert "Today" in (
        by_type["bento_showcase"]["top_left"] + " " + by_type["bento_showcase"]["center"]
    )
    assert "Làm nhóm" in by_type["ai_prompt_modal"]["phrase1"]
    assert "5 dự án cá nhân" in by_type["venn_chart_split"]["line1"]
    assert "5 đô" in by_type["venn_chart_split"]["line2"]
    assert by_type["ai_tree_builder"]["phase2_suffix"] == ""
    assert any("ngôn ngữ tự nhiên" in n["title"] for n in by_type["ai_tree_builder"]["nodes"])
    assert "Cá nhân" in by_type["persona_roller"]["personas"]
    assert "Đội nhóm" in by_type["persona_roller"]["personas"]
    assert by_type["skyline_outro"]["domain"] == "todoist.com"
    assert "Todoist" in (
        by_type["skyline_outro"]["tagline1"] + " " + by_type["skyline_outro"]["tagline2"]
    )


def test_modular_script_gen_fallback_and_palette_variants(tmp_path: Path) -> None:
    import asyncio

    from worker.render.modular_saas import _apply_media_slots
    from worker.render.modular_script_gen import (
        FORMAT_LENGTHS,
        generate_modular_script,
        resolve_modular_palette,
    )

    pkb = {
        "identity": {
            "name": {"value": "Todoist"},
            "tagline": {"value": "Tổ chức công việc & cuộc sống gọn gàng"},
        },
        "features": [
            {"name": "Nhập việc tự nhiên", "description": "Gõ câu nói tự nhận ngày giờ"},
            {"name": "Lịch tuần trực quan", "description": "Xem toàn bộ tuần trên một màn hình"},
            {"name": "Không gian nhóm", "description": "Tách biệt việc nhóm và cá nhân"},
        ],
        "pricing": {"plans": [{"name": "Beginner", "list_price": 0, "currency": "USD"}]},
        "audiences": [{"segment": "Individuals"}, {"segment": "Teams"}],
    }

    # Test palette presets including dark mode & brand adaptive
    pal_dark = resolve_modular_palette("midnight-neon")
    assert pal_dark["dark"] is True and pal_dark["paper"] == "#0c1017"
    pal_brand = resolve_modular_palette("brand-adaptive", "#E44332")
    assert pal_brand["green"] == "#e44332" and pal_brand["dark"] is False
    pal_mono = resolve_modular_palette("minimal-mono", "#2563EB")
    assert pal_mono["green"] == "#2563eb"

    # Test format lengths & variation seed differences
    async def _run() -> tuple[dict[str, object], dict[str, object]]:
        a = await generate_modular_script(
            product={"name": "Todoist", "website_url": "https://todoist.com"},
            pkb=pkb,
            story_angle="pain-solution",
            format_length="short",
            variation_seed=1,
            detected_brand_color="#E44332",
        )
        b = await generate_modular_script(
            product={"name": "Todoist", "website_url": "https://todoist.com"},
            pkb=pkb,
            story_angle="proof-pricing",
            format_length="standard",
            variation_seed=2,
            previous_summary=str(a["summary"]),
            detected_brand_color="#E44332",
        )
        return a, b

    res_short, res_std = asyncio.run(_run())
    scenes_short = res_short["scenes"]
    scenes_std = res_std["scenes"]
    assert isinstance(scenes_short, list) and len(scenes_short) == len(FORMAT_LENGTHS["short"])
    assert isinstance(scenes_std, list) and len(scenes_std) == len(FORMAT_LENGTHS["standard"])
    assert res_short["story_angle"] == "pain-solution"
    assert res_std["story_angle"] == "proof-pricing"
    assert res_short["has_detected_brand_color"] is True
    assert res_short["recommended_palette_preset"] == "brand-adaptive"

    # Test multi-slot product media assignment
    img1 = tmp_path / "shot1.png"
    img2 = tmp_path / "shot2.png"
    img3 = tmp_path / "shot3.png"
    for p in (img1, img2, img3):
        p.write_bytes(b"png")
    _apply_media_slots(scenes_std, [img1, img2, img3])
    with_media = [s["type"] for s in scenes_std if (s.get("data") or {}).get("image_url")]
    assert "bento_showcase" in with_media
    assert "hero_modal" in with_media
    assert "ai_tree_builder" in with_media


def test_kinetic_script_gen_short_words_and_theme_presets(tmp_path: Path) -> None:
    import asyncio

    from worker.render.kinetic_promo import _STAT_EXTRACT_RE, _inject_portfolio_images
    from worker.render.kinetic_script_gen import (
        KINETIC_FORMAT_LENGTHS,
        generate_kinetic_script,
        resolve_kinetic_theme,
    )

    # Không còn nhận nhầm "50 mẫu" thành "50m"
    assert _STAT_EXTRACT_RE.findall("Todoist có hơn 50 mẫu dự án") == []
    assert _STAT_EXTRACT_RE.findall("Tăng 3.3x và +400%") == ["3.3x", "+400%"]

    theme_crimson = resolve_kinetic_theme("crimson-agency")
    assert theme_crimson["primary"] == "#DC0A14"
    theme_brand = resolve_kinetic_theme("brand-glow", "#2563EB")
    assert theme_brand["primary"] == "#2563EB"

    pkb = {
        "identity": {"name": {"value": "Todoist"}},
        "features": [
            {"name": "Ghi việc nhanh", "description": "Nhập câu nói tự nhận ngày"},
            {"name": "Lịch tuần", "description": "Xem việc theo tuần"},
            {"name": "Làm nhóm", "description": "Không gian chung tách biệt"},
            {"name": "50+ mẫu", "description": "Bắt đầu dự án ngay"},
        ],
        "pricing": {"plans": [{"name": "Beginner", "list_price": 0, "currency": "USD"}]},
    }

    async def _run() -> dict[str, object]:
        return await generate_kinetic_script(
            product={"name": "Todoist", "website_url": "https://todoist.com"},
            pkb=pkb,
            story_angle="brand-impact",
            format_length="full",
            variation_seed=1,
        )

    res = asyncio.run(_run())
    scenes = res["scenes"]
    assert isinstance(scenes, list) and len(scenes) == len(KINETIC_FORMAT_LENGTHS["full"])
    types = [s["type"] for s in scenes]
    # Đủ các beat flash Trắng/Đỏ đặc trưng như video gốc Cynosure
    assert "blank_flash" in types
    assert "cursor_select_zoom" in types
    assert "kinetic_pan_trio" in types

    img = tmp_path / "shot.png"
    img.write_bytes(b"png")
    _inject_portfolio_images(scenes, [img], "todoist.com")
    pf = next(s for s in scenes if s["type"] == "portfolio_flash")
    assert any(slide.get("kind") == "image" for slide in pf["data"]["slides"])


def test_stomp_typo_registered_scripts_palettes_and_elevenlabs_sfx(tmp_path: Path) -> None:
    import asyncio

    from worker.render.elevenlabs_audio import DEFAULT_SFX_PROMPTS
    from worker.render.stomp_script_gen import generate_stomp_script, resolve_stomp_palette
    from worker.render.stomp_typo import (
        STOMP_STAGE_HTML,
        _apply_stomp_media,
        _parse_custom_stomp_script,
        _plan_stomp_sfx_events,
    )

    assert "stomp-typo" in PRO_TEMPLATES
    assert "stomp-typo" in SUPPORTED_TEMPLATES
    assert TEMPLATE_DEFAULT_BGM_PRESET["stomp-typo"] == "stomp-percussion"
    assert STOMP_STAGE_HTML.is_file()
    bgm = resolve_bgm_path("stomp-percussion")
    assert bgm is not None and bgm.is_file()
    assert {
        "whoosh",
        "bass_hit",
        "perc_hit",
        "perc_accent",
        "digital_tick",
        "impact_tail",
        "slash_cut",
        "flash_impact",
    } <= set(DEFAULT_SFX_PROMPTS)

    pal_mint = resolve_stomp_palette("cyber-mint")
    assert pal_mint["dark"] == "#1d0e4b" and pal_mint["accent"] == "#3ae873"
    pal_brand = resolve_stomp_palette("brand-stomp", "#2563EB")
    assert pal_brand["accent"] == "#2563EB"

    pkb = {
        "identity": {"name": {"value": "Todoist"}},
        "features": [
            {"name": "Nhập việc nhanh", "description": "Ghi việc tức thì"},
            {"name": "Lịch tuần", "description": "Xem lịch trực quan"},
            {"name": "Làm nhóm", "description": "Không gian chung"},
        ],
        "pricing": {"plans": [{"name": "Beginner", "list_price": 0, "currency": "USD"}]},
    }

    async def _run() -> tuple[dict[str, object], dict[str, object]]:
        t = await generate_stomp_script(
            product={"name": "Todoist", "website_url": "https://todoist.com"},
            pkb=pkb,
            story_angle="launch-punch",
            format_length="teaser",
            variation_seed=1,
        )
        a = await generate_stomp_script(
            product={"name": "Todoist", "website_url": "https://todoist.com"},
            pkb=pkb,
            story_angle="pain-fix",
            format_length="ads",
            variation_seed=2,
        )
        return t, a

    res_teaser, res_ads = asyncio.run(_run())
    sc_teaser = res_teaser["scenes"]
    sc_ads = res_ads["scenes"]
    assert res_teaser["language"] == "en"
    assert isinstance(sc_teaser, list) and len(sc_teaser) == 7
    assert isinstance(sc_ads, list) and len(sc_ads) == 10
    echo_sc = next(s for s in sc_teaser if s["type"] == "echo_stack")
    assert echo_sc["data"]["word"] == "TODOIST"
    assert {s["type"] for s in sc_teaser} >= {
        "curtain_word",
        "slash_swap",
        "micro_echo_word",
        "echo_stack",
        "black_flash_lockup",
    }

    img = tmp_path / "home.png"
    img.write_bytes(b"png")
    _apply_stomp_media(sc_ads, [img])
    media_sc = next(s for s in sc_ads if s["type"] == "media_stomp")
    assert media_sc["data"]["image_url"].startswith("file://")

    timeline = []
    cur = 0.0
    for sc in sc_ads:
        d = float(sc["duration_s"])
        timeline.append({"id": sc["id"], "type": sc["type"], "start": cur, "end": cur + d})
        cur += d
    events = _plan_stomp_sfx_events(timeline, "dramatic")
    kinds = {ev.kind for ev in events}
    assert {
        "whoosh",
        "bass_hit",
        "perc_hit",
        "perc_accent",
        "digital_tick",
        "impact_tail",
        "slash_cut",
        "flash_impact",
    } <= kinds
    parsed = _parse_custom_stomp_script(json.dumps({"scenes": sc_teaser[:3]}))
    assert parsed is not None and len(parsed["scenes"]) == 3


def test_swiss_lab_registered_scripts_palettes_and_audio(tmp_path: Path) -> None:
    import asyncio

    from worker.render.elevenlabs_audio import DEFAULT_SFX_PROMPTS
    from worker.render.swiss_lab import (
        SWISS_STAGE_HTML,
        _apply_swiss_media,
        _parse_custom_swiss_script,
        _plan_swiss_audio_events,
    )
    from worker.render.swiss_script_gen import generate_swiss_script, resolve_swiss_palette

    assert "swiss-lab" in PRO_TEMPLATES
    assert "swiss-lab" in SUPPORTED_TEMPLATES
    assert SWISS_STAGE_HTML.is_file()
    assert {"tech_kick", "tech_clap", "glitch_blip", "synth_chord"} <= set(DEFAULT_SFX_PROMPTS)

    pal_def = resolve_swiss_palette("vermilion-carbon")
    assert pal_def["dark"] == "#111111" and pal_def["accent"] == "#E53E22"
    pal_brand = resolve_swiss_palette("brand-lab", "#2563EB")
    assert pal_brand["accent"] == "#2563EB"

    pkb = {
        "identity": {"name": {"value": "Linear"}, "tagline": {"value": "Built for modern teams"}},
        "features": [
            {"name": "Issue Tracking", "description": "Fast keyboard workflows"},
            {"name": "Cycles", "description": "Momentum sprints"},
            {"name": "Roadmaps", "description": "Plan releases"},
            {"name": "Insights", "description": "Real-time metrics"},
        ],
        "pricing": {"plans": [{"name": "Free", "list_price": 0, "currency": "USD"}]},
    }

    async def _run() -> dict[str, object]:
        return await generate_swiss_script(
            product={"name": "Linear", "website_url": "https://linear.app"},
            pkb=pkb,
            story_angle="product-showreel",
            format_length="standard",
            variation_seed=1,
        )

    res = asyncio.run(_run())
    scenes = res["scenes"]
    assert res["language"] == "en"
    assert isinstance(scenes, list) and len(scenes) == 9
    assert round(sum(float(s["duration_s"]) for s in scenes), 2) == 15.0

    img1 = tmp_path / "shot1.png"
    img2 = tmp_path / "shot2.png"
    img1.write_bytes(b"png")
    img2.write_bytes(b"png")
    _apply_swiss_media(scenes, [img1, img2])
    depth_sc = next(s for s in scenes if s["type"] == "depth_carousel")
    img_urls = [c["image_url"] for c in depth_sc["data"]["cards"] if c.get("image_url")]
    assert len(img_urls) >= 2

    timeline = []
    cur = 0.0
    for sc in scenes:
        d = float(sc["duration_s"])
        timeline.append({"id": sc["id"], "type": sc["type"], "start": cur, "end": cur + d})
        cur += d
    events = _plan_swiss_audio_events(timeline, "dramatic", tempo_bpm=120)
    kinds = {ev.kind for ev in events}
    assert {
        "tech_kick",
        "tech_clap",
        "digital_tick",
        "glitch_blip",
        "whoosh",
        "impact_tail",
        "synth_chord",
    } <= kinds
    parsed = _parse_custom_swiss_script(json.dumps({"scenes": scenes[:3]}))
    assert parsed is not None and len(parsed["scenes"]) == 3


def test_kinetic_promo_registered_and_assets_present() -> None:
    assert "kinetic-promo" in PRO_TEMPLATES
    assert "kinetic-promo" in SUPPORTED_TEMPLATES
    assert TEMPLATE_DEFAULT_BGM_PRESET["kinetic-promo"] == "kinetic-funk"
    assert STAGE_HTML_PATH.is_file()
    assert normalize_bgm_preset("kinetic-funk") == "kinetic-funk"
    assert normalize_sfx_preset("dramatic") == "dramatic"
    bgm = resolve_bgm_path("kinetic-funk")
    assert bgm is not None and bgm.is_file()


def test_build_kinetic_scenes_from_p1_script(tmp_path: Path) -> None:
    img = tmp_path / "home.png"
    img.write_bytes(b"png")
    script = {
        "scenes": [
            {
                "scene_id": "s01",
                "role": "hook",
                "narration_segments": [{"text": "Mỗi thương hiệu bắt đầu từ trang trắng."}],
            },
            {
                "scene_id": "s02",
                "role": "problem",
                "narration_segments": [{"text": "Thông điệp mờ nhạt, tương tác thấp."}],
            },
            {
                "scene_id": "s03",
                "role": "feature",
                "narration_segments": [{"text": "Tăng CTR lên 3.3x và +2500 khách hàng mới."}],
            },
            {
                "scene_id": "s04",
                "role": "demo",
                "narration_segments": [{"text": "Xem giao diện trực quan ngay trên web."}],
            },
            {
                "scene_id": "s05",
                "role": "cta",
                "narration_segments": [{"text": "Trải nghiệm Nova Studio ngay hôm nay."}],
            },
        ]
    }
    scenes = build_kinetic_scenes_from_p1_script(
        script,
        {
            "product_name": "Nova Studio",
            "website_url": "https://nova-studio.app",
            "scene_overrides": {"s01": {"headline": "Thương hiệu Bắt Đầu"}},
        },
        [img],
    )
    types = [sc["type"] for sc in scenes]
    assert types[0] == "cursor_pill_headline"
    assert "trash_painpoints" in types
    assert "wave_metrics" in types
    assert "portfolio_flash" in types
    assert "cta_move" in types
    assert types[-1] == "outro_cursor"


def test_parse_custom_kinetic_script_and_dramatic_sfx() -> None:
    raw = json.dumps(
        {
            "theme": {"primary": "#dc0a14"},
            "scenes": [
                {
                    "id": "k1",
                    "type": "cursor_pill_headline",
                    "narration": "Xin chào",
                    "data": {"prefix": "Xin", "highlight": "Chào"},
                },
                {
                    "id": "k2",
                    "type": "invalid_type_should_be_skipped",
                    "narration": "Bỏ qua",
                },
                {
                    "id": "k3",
                    "type": "cta_move",
                    "narration": "Chuyển động ngay",
                    "data": {"giant_top": "MO", "giant_bottom": "VE"},
                },
                {
                    "id": "k4",
                    "type": "outro_cursor",
                    "narration": "Nova",
                    "data": {"word1": "NOVA", "word2": "STUDIO"},
                },
            ],
        }
    )
    parsed = _parse_custom_kinetic_script(raw)
    assert parsed is not None
    assert len(parsed["scenes"]) == 3
    timeline = [
        {"id": "k1", "type": "cursor_pill_headline", "start": 0.0, "end": 2.4, "data": {}},
        {"id": "k3", "type": "cta_move", "start": 2.4, "end": 6.0, "data": {}},
        {"id": "k4", "type": "outro_cursor", "start": 6.0, "end": 8.4, "data": {}},
    ]
    events = _plan_kinetic_sfx_events(timeline, "dramatic")
    kinds = {ev.kind for ev in events}
    assert {"click", "pop", "riser", "sub_drop", "whip_whoosh", "cta_chime"} <= kinds


def test_elevenlabs_sfx_force_refresh_bypasses_disk_cache(
    tmp_path: Path, monkeypatch: object
) -> None:
    import array
    import wave

    from pydantic import SecretStr
    from pytest import MonkeyPatch

    from worker.render import elevenlabs_audio as el
    from worker.settings import Settings

    assert isinstance(monkeypatch, MonkeyPatch)
    calls: list[str] = []

    class _FakeResp:
        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            return b"fake-mp3"

    def _fake_urlopen(req: object, timeout: float = 25) -> _FakeResp:
        del timeout
        calls.append(str(getattr(req, "full_url", "")))
        return _FakeResp()

    def _fake_decode(raw: bytes, out_wav: Path, ffmpeg_bin: str, *, channels: int) -> Path:
        del raw, ffmpeg_bin
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_wav), "wb") as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(2)
            wf.setframerate(el.SAMPLE_RATE)
            wf.writeframes(array.array("h", [12000] * 1200).tobytes())
        return out_wav

    monkeypatch.setattr(el, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(el.urllib.request, "urlopen", _fake_urlopen)
    monkeypatch.setattr(el, "_decode_to_wav", _fake_decode)

    settings = Settings(elevenlabs_api_key=SecretStr("sk_test_key"))
    # Gọi 2 lần với force_refresh=True phải gọi API mới cả 2 lần, không dùng cache cũ
    s1 = el.fetch_elevenlabs_sfx_samples("click", settings, force_refresh=True, work_dir=tmp_path)
    s2 = el.fetch_elevenlabs_sfx_samples("click", settings, force_refresh=True, work_dir=tmp_path)
    assert s1 is not None and len(s1) == 1200
    assert s2 is not None and len(s2) == 1200
    assert len(calls) == 2
    assert not (tmp_path / "cache" / "sfx").exists()

    # Chế độ mặc định (force_refresh=False) chỉ gọi 1 lần rồi tái sử dụng cache đĩa
    c1 = el.fetch_elevenlabs_sfx_samples("click", settings, force_refresh=False)
    c2 = el.fetch_elevenlabs_sfx_samples("click", settings, force_refresh=False)
    assert c1 is not None and c2 is not None
    assert len(calls) == 3
    assert (tmp_path / "cache" / "sfx").exists()


def test_stomp_slot_based_pool_and_anti_repetition_history(tmp_path: Path) -> None:
    import asyncio

    from worker.render.stomp_script_gen import generate_stomp_script
    from worker.render.stomp_typo import (
        _apply_stomp_media,
        _parse_custom_stomp_script,
        _plan_stomp_sfx_events,
    )
    from worker.render.stomp_variation import (
        VALID_STOMP_GROOVE_PATTERNS,
        VALID_STOMP_SCENE_TYPES,
        VALID_STOMP_VISUAL_STYLES,
        extract_stomp_history_from_jobs,
        load_local_stomp_history,
        pick_stomp_variation,
        record_local_stomp_history,
    )

    pkb = {
        "identity": {"name": {"value": "Todoist"}, "tagline": {"value": "Organize your work"}},
        "features": [
            {"name": "Quick Add", "description": "Natural language capture"},
            {"name": "Calendar View", "description": "Plan week clearly"},
            {"name": "Team Workspaces", "description": "Shared projects"},
            {"name": "Templates", "description": "50+ ready templates"},
        ],
        "pricing": {"plans": [{"name": "Free", "list_price": 0, "currency": "USD"}]},
    }

    # 1) 6 lần render liên tiếp (mô phỏng DB history tăng dần sau mỗi lần xuất) phải tạo ra
    # 6 fingerprint khác nhau hoàn toàn, không lặp archetype/visual_style liền kề.
    rendered_jobs: list[dict[str, object]] = []
    fingerprints: list[str] = []
    archetypes: list[str] = []
    styles: list[str] = []
    all_seen_scene_types: set[str] = set()

    async def _gen_one(history: list[dict[str, object]]) -> dict[str, object]:
        return await generate_stomp_script(
            product={"name": "Todoist", "website_url": "https://todoist.com"},
            pkb=pkb,
            story_angle="launch-punch",
            format_length="showcase",
            variation_seed=1,  # Kể cả user không tăng seed, lịch sử vẫn ép sang biến thể mới!
            recent_history=history,
        )

    for idx in range(6):
        history = extract_stomp_history_from_jobs(rendered_jobs)
        res = asyncio.run(_gen_one(history))
        var = res["variation"]
        assert isinstance(var, dict)
        fp = str(var["fingerprint"])
        arch = str(var["archetype"])
        vstyle = str(var["visual_style"])
        scenes = res["scenes"]
        assert isinstance(scenes, list) and len(scenes) == 13
        assert vstyle in VALID_STOMP_VISUAL_STYLES
        assert str(var["groove_pattern"]) in VALID_STOMP_GROOVE_PATTERNS
        for sc in scenes:
            assert sc["type"] in VALID_STOMP_SCENE_TYPES
            all_seen_scene_types.add(str(sc["type"]))
        fingerprints.append(fp)
        archetypes.append(arch)
        styles.append(vstyle)
        if idx > 0:
            assert arch != archetypes[-2]
            assert vstyle != styles[-2]
        # Giả lập lưu result_manifest vào Supabase generation_jobs (mới nhất ở đầu list)
        rendered_jobs.insert(
            0,
            {
                "id": f"job-{idx}",
                "job_type": "video",
                "render_profile": "stomp-typo",
                "result_manifest": {
                    "template": "stomp-typo",
                    "stomp_variation": var,
                    "palette": {"preset": res["recommended_palette_preset"]},
                },
            },
        )

    assert len(set(fingerprints)) == 6
    assert len(set(archetypes)) == 6
    # Phải thực sự dùng các scene mới của Slot-Based Pool chứ không chỉ xáo 6 cảnh cũ
    assert {"split_clap", "ticker_slam", "grid_flash", "zoom_punch", "frame_split_media"} <= (
        all_seen_scene_types
    )

    # 2) Local JSON history fallback + exclude_fingerprints hoạt động chuẩn
    record_local_stomp_history(
        "prod-1", {"fingerprint": fingerprints[0], "archetype": archetypes[0]}, store_dir=tmp_path
    )
    loaded = load_local_stomp_history("prod-1", store_dir=tmp_path)
    assert len(loaded) == 1 and loaded[0]["fingerprint"] == fingerprints[0]
    next_plan = pick_stomp_variation(
        format_length="ads",
        variation_seed=1,
        recent_history=loaded,
        exclude_fingerprints=[fingerprints[1]],
    )
    assert next_plan.fingerprint not in {fingerprints[0], fingerprints[1]}

    # 3) Hydrate ảnh cho cả `media_stomp` & `frame_split_media` + parse custom script giữ variation
    img1 = tmp_path / "shot1.png"
    img2 = tmp_path / "shot2.png"
    img1.write_bytes(b"png")
    img2.write_bytes(b"png")
    sample_scenes = [
        {"id": "s1", "type": "zoom_punch", "duration_s": 0.9375, "data": {"word": "FAST"}},
        {
            "id": "s2",
            "type": "split_clap",
            "duration_s": 1.875,
            "data": {"word_before": "OLD", "word_after": "NEW"},
        },
        {"id": "s3", "type": "ticker_slam", "duration_s": 1.40625, "data": {"word": "SMART"}},
        {"id": "s4", "type": "grid_flash", "duration_s": 0.9375, "data": {"word": "CLEAR"}},
        {"id": "s5", "type": "frame_split_media", "duration_s": 1.875, "data": {"label": "DEMO"}},
        {"id": "s6", "type": "media_stomp", "duration_s": 1.875, "data": {"label": "UI"}},
        {
            "id": "s7",
            "type": "black_flash_lockup",
            "duration_s": 2.8125,
            "data": {"brand": "TODOIST", "lockup_variant": "split-reveal"},
        },
    ]
    _apply_stomp_media(sample_scenes, [img1, img2])
    assert str(sample_scenes[4]["data"].get("image_url", "")).startswith("file://")
    assert str(sample_scenes[5]["data"].get("image_url", "")).startswith("file://")
    assert sample_scenes[4]["data"]["image_url"] != sample_scenes[5]["data"]["image_url"]

    parsed = _parse_custom_stomp_script(
        json.dumps(
            {
                "scenes": sample_scenes,
                "variation": {"visual_style": "editorial-grid", "groove_pattern": "double-kick"},
            }
        )
    )
    assert parsed is not None and len(parsed["scenes"]) == 7
    assert parsed["variation"]["visual_style"] == "editorial-grid"

    timeline = []
    cur = 0.0
    for sc in sample_scenes:
        d = float(sc["duration_s"])
        timeline.append({"id": sc["id"], "type": sc["type"], "start": cur, "end": cur + d})
        cur += d
    for groove in VALID_STOMP_GROOVE_PATTERNS:
        ev = _plan_stomp_sfx_events(timeline, "dramatic", groove_pattern=groove)
        assert {
            "whoosh",
            "bass_hit",
            "perc_hit",
            "digital_tick",
            "flash_impact",
            "impact_tail",
        } <= {e.kind for e in ev}


def test_p1_canvas_slot_pool_and_anti_repetition_for_3_templates(tmp_path: Path) -> None:
    from worker.render.canvas import build_offset_shadow_layers
    from worker.render.layouts import plan_scene_layouts
    from worker.render.offset_lite_canvas import build_offset_lite_layers
    from worker.render.p1_variation import (
        P1_VARIATION_TEMPLATES,
        VALID_P1_BG_PATTERNS,
        VALID_P1_CARD_STYLES,
        VALID_P1_MOTION_PROFILES,
        extract_p1_history_from_jobs,
        load_local_p1_history,
        pick_p1_variation,
        record_local_p1_history,
    )
    from worker.render.social_canvas import build_social_media_layers

    img = tmp_path / "shot.png"
    img.write_bytes(b"png")
    sample_prepared = [
        {
            "id": "s01",
            "scene": {"scene_id": "s01", "role": "hook", "claims": [{"text": "Nhanh gấp 3 lần"}]},
            "override": {},
            "role": "hook",
            "headline": "Tăng tốc làm việc mỗi ngày",
            "narration": "Tăng tốc làm việc mỗi ngày cùng trợ lý thông minh.",
            "asset": img,
        },
        {
            "id": "s02",
            "scene": {
                "scene_id": "s02",
                "role": "demo",
                "claims": [{"text": "Giao diện trực quan"}],
            },
            "override": {},
            "role": "demo",
            "headline": "Thao tác trực tiếp trong 1 cú nhấp",
            "narration": "Xem giao diện trực quan ngay trên trình duyệt.",
            "asset": img,
        },
        {
            "id": "s03",
            "scene": {
                "scene_id": "s03",
                "role": "feature",
                "claims": [{"text": "Đồng bộ 50+ mẫu"}],
            },
            "override": {},
            "role": "feature",
            "headline": "Kho 50+ mẫu dựng sẵn",
            "narration": "Hơn 50 mẫu dựng sẵn cho mọi đội nhóm.",
            "asset": img,
        },
        {
            "id": "s04",
            "scene": {
                "scene_id": "s04",
                "role": "proof",
                "claims": [{"text": "Gói miễn phí 0đ và Pro $5"}],
            },
            "override": {},
            "role": "proof",
            "headline": "Miễn phí bắt đầu, Pro từ $5",
            "narration": "So sánh gói miễn phí và gói Pro $5 mỗi tháng.",
            "asset": img,
        },
        {
            "id": "s05",
            "scene": {"scene_id": "s05", "role": "cta", "claims": []},
            "override": {},
            "role": "cta",
            "headline": "Trải nghiệm ngay hôm nay",
            "narration": "Truy cập trang chủ để dùng thử ngay.",
            "asset": None,
        },
    ]

    for tpl in P1_VARIATION_TEMPLATES:
        rendered_jobs: list[dict[str, object]] = []
        fingerprints: list[str] = []
        archetypes: list[str] = []
        patterns: list[str] = []
        layout_seqs: list[tuple[str, ...]] = []

        for idx in range(6):
            hist = extract_p1_history_from_jobs(rendered_jobs, template=tpl)
            plan = pick_p1_variation(template=tpl, variation_seed=1, recent_history=hist)
            assert plan.bg_pattern in VALID_P1_BG_PATTERNS
            assert plan.card_style in VALID_P1_CARD_STYLES
            assert plan.motion_profile in VALID_P1_MOTION_PROFILES

            scene_plans = plan_scene_layouts(sample_prepared, template=tpl, variation_plan=plan)
            assert len(scene_plans) == 5
            # Luật chống lặp liền kề vẫn luôn giữ trong cùng 1 video
            for a, b in zip(scene_plans, scene_plans[1:], strict=False):
                assert a.layout != b.layout

            seq = tuple(p.layout for p in scene_plans)
            fingerprints.append(plan.fingerprint)
            archetypes.append(plan.archetype)
            patterns.append(plan.bg_pattern)
            layout_seqs.append(seq)
            if idx > 0:
                assert plan.archetype != archetypes[-2]
                assert plan.bg_pattern != patterns[-2]

            var_dict = plan.to_dict(layout_sequence=list(seq))
            rendered_jobs.insert(
                0,
                {
                    "id": f"{tpl}-job-{idx}",
                    "job_type": "video",
                    "render_profile": tpl,
                    "result_manifest": {"template": tpl, "template_variation": var_dict},
                },
            )

        assert len(set(fingerprints)) == 6
        assert len(set(archetypes)) == 6
        assert len(set(layout_seqs)) >= 3

        # Local JSON history fallback cho từng template
        record_local_p1_history(
            "prod-x",
            {"fingerprint": fingerprints[0], "archetype": archetypes[0]},
            template=tpl,
            store_dir=tmp_path,
        )
        loaded = load_local_p1_history("prod-x", template=tpl, store_dir=tmp_path)
        assert len(loaded) == 1 and loaded[0]["fingerprint"] == fingerprints[0]

    # Render thử cả 4 bg_pattern trên cả 3 canvas builder (720p) để bảo đảm không lỗi Pillow
    for pat_idx, pat in enumerate(VALID_P1_BG_PATTERNS):
        var = pick_p1_variation(template="offset-shadow", variation_seed=pat_idx + 1)
        scene_plan = plan_scene_layouts(
            sample_prepared[:1], template="offset-shadow", variation_plan=var
        )[0]
        from dataclasses import replace

        forced = replace(scene_plan, bg_pattern=pat, card_style=VALID_P1_CARD_STYLES[pat_idx % 3])
        os_out = build_offset_shadow_layers(
            output_dir=tmp_path / f"os_{pat}",
            scene_id="s01",
            width=720,
            height=1280,
            scene=sample_prepared[0]["scene"],
            override={},
            headline="Tăng tốc làm việc",
            badge="MỞ ĐẦU",
            narration="Tăng tốc làm việc mỗi ngày.",
            scene_index=1,
            scene_total=5,
            product_name="Todoist",
            website_url="https://todoist.com",
            bg_hex="faf3ec",
            accent_hex="e44332",
            card_hex="ffffff",
            media_size=(1280, 720),
            is_video_media=False,
            template_effects=True,
            layout_plan=forced,
        )
        assert os_out.bg_path.is_file()

        ol_out = build_offset_lite_layers(
            output_dir=tmp_path / f"ol_{pat}",
            scene_id="s01",
            width=720,
            height=1280,
            scene=sample_prepared[0]["scene"],
            override={},
            headline="Tăng tốc làm việc",
            badge="MỞ ĐẦU",
            narration="Tăng tốc làm việc mỗi ngày.",
            scene_index=1,
            scene_total=5,
            product_name="Todoist",
            website_url="https://todoist.com",
            bg_hex="0f766e",
            accent_hex="facc15",
            card_hex="ffffff",
            media_size=(1280, 720),
            is_video_media=False,
            template_effects=True,
            layout_plan=forced,
        )
        assert ol_out.bg_path.is_file()

        sm_out = build_social_media_layers(
            output_dir=tmp_path / f"sm_{pat}",
            scene_id="s01",
            width=720,
            height=1280,
            scene=sample_prepared[0]["scene"],
            override={},
            headline="Tăng tốc làm việc",
            badge="MỞ ĐẦU",
            narration="Tăng tốc làm việc mỗi ngày.",
            scene_index=1,
            scene_total=5,
            product_name="Todoist",
            website_url="https://todoist.com",
            bg_hex="ffffff",
            accent_hex="e1306c",
            card_hex="ffffff",
            media_size=(1280, 720),
            is_video_media=False,
            template_effects=True,
            layout_plan=forced,
        )
        assert sm_out.bg_path.is_file()


def test_review_pro_and_all_remaining_templates_color_and_component_variations(
    tmp_path: Path,
) -> None:
    """Kiểm tra chống lặp, xoay màu & thành phần nội bộ cho review-pro, kinetic, modular, swiss."""
    from dataclasses import replace
    from typing import Any

    from worker.render.kinetic_script_gen import resolve_kinetic_theme
    from worker.render.layouts import plan_scene_layouts
    from worker.render.modular_script_gen import resolve_modular_palette
    from worker.render.motion_variation import (
        MOTION_VARIATION_TEMPLATES,
        apply_kinetic_variation_to_scenes,
        apply_modular_variation_to_scenes,
        apply_swiss_variation_to_scenes,
        extract_motion_history_from_jobs,
        load_local_motion_history,
        pick_motion_variation,
        record_local_motion_history,
    )
    from worker.render.p1_variation import (
        P1_VARIATION_TEMPLATES,
        VALID_P1_BG_PATTERNS,
        VALID_P1_CARD_STYLES,
        choose_p1_design_palette,
        pick_p1_variation,
    )
    from worker.render.review_pro_canvas import build_review_pro_layers
    from worker.render.swiss_script_gen import resolve_swiss_palette

    assert "review-pro" in P1_VARIATION_TEMPLATES

    # 1. Tất cả 4 template P1 (gồm review-pro) xoay màu palette qua 6 lần Automation nối tiếp
    for tpl in P1_VARIATION_TEMPLATES:
        history: list[dict[str, Any]] = []
        pal_ids: list[str] = []
        rec_ids: list[str] = []
        for _ in range(6):
            plan = pick_p1_variation(template=tpl, variation_seed=1, recent_history=history)
            pal_ids.append(plan.palette_id)
            merged, rec_id = choose_p1_design_palette(
                template=tpl,
                plan=plan,
                existing_palettes=[
                    {
                        "id": "brand-soft",
                        "name": "Brand",
                        "reason": "Web",
                        "bg_color": "#FAF3EC",
                        "accent_color": "#E44332",
                        "card_color": "#FFFFFF",
                        "text_color": "#111827",
                    }
                ],
                has_history=bool(history),
                current_recommended_id="brand-soft",
            )
            assert any(p["id"] == rec_id for p in merged)
            rec_ids.append(rec_id)
            history.insert(0, plan.to_dict())
        assert len(set(pal_ids)) == 6
        assert len(set(rec_ids[1:])) == 5  # Từ lần 2 trở đi luôn đổi bảng màu khác nhau

    # 2. Review Pro canvas dựng đủ 4 bg_pattern x 3 card_style (cả tối & sáng) không lỗi
    sample_prepared = [
        {
            "id": "s01",
            "role": "hook",
            "headline": "Demo giao diện thực tế",
            "narration": "Trải nghiệm ngay thao tác mượt mà.",
            "scene": {"role": "hook", "claims": [{"text": "Nhanh gấp 3 lần"}]},
            "override": {},
            "asset": None,
        }
    ]
    base_plan = plan_scene_layouts(sample_prepared, template="review-pro")[0]
    for idx, pat in enumerate(VALID_P1_BG_PATTERNS):
        forced = replace(base_plan, bg_pattern=pat, card_style=VALID_P1_CARD_STYLES[idx % 3])
        is_light = idx == 3
        rp_out = build_review_pro_layers(
            output_dir=tmp_path / f"rp_{pat}",
            scene_id="s01",
            width=720,
            height=1280,
            scene=sample_prepared[0]["scene"],
            override={},
            headline="Demo sản phẩm",
            badge="DEMO",
            narration="Trải nghiệm thao tác mượt mà.",
            scene_index=1,
            scene_total=4,
            product_name="Reviewlab",
            website_url="https://reviewlab.app",
            bg_hex="f4f6fa" if is_light else "07110d",
            accent_hex="2563eb" if is_light else "8ee8bc",
            card_hex="ffffff" if is_light else "15231d",
            media_size=(1280, 720),
            is_video_media=False,
            template_effects=True,
            layout_plan=forced,
        )
        assert rp_out.bg_path.is_file()

    # 3. 3 template Motion Graphics còn lại: 6 lần nối tiếp đổi màu + góc kể + đồ họa nội bộ
    for tpl in MOTION_VARIATION_TEMPLATES:
        history = []
        fps: list[str] = []
        colors: list[str] = []
        archs: list[str] = []
        for _ in range(6):
            plan = pick_motion_variation(
                template=tpl,
                variation_seed=1,
                has_brand_color=True,
                recent_history=history,
            )
            fps.append(plan.fingerprint)
            colors.append(plan.color_preset)
            archs.append(plan.archetype)
            entry = plan.to_dict()
            history.insert(0, entry)
            record_local_motion_history("prod-1", entry, template=tpl, store_dir=tmp_path)

        assert len(set(fps)) == 6
        assert len(set(archs)) == 6
        assert len(set(colors)) == 6
        # Không lặp màu ở 2 lần liên tiếp
        for a, b in zip(colors, colors[1:], strict=False):
            assert a != b

        loaded = load_local_motion_history("prod-1", template=tpl, store_dir=tmp_path)
        assert len(loaded) == 6
        fake_jobs = [
            {
                "id": f"j{i}",
                "status": "completed",
                "render_profile": tpl,
                "result_manifest": {"template": tpl, "template_variation": h},
            }
            for i, h in enumerate(history)
        ]
        extracted = extract_motion_history_from_jobs(fake_jobs, template=tpl)
        assert len(extracted) == 6

    # 4. Kiểm tra các bảng màu mới resolve hợp lệ & sắp cảnh giữ nguyên Đầu/Cuối
    assert resolve_kinetic_theme("cobalt-surge")["primary"] == "#2563EB"
    assert resolve_kinetic_theme("rose-kinetic")["primary"] == "#E11D48"
    assert resolve_modular_palette("nordic-cobalt")["green"] == "#2563eb"
    assert resolve_modular_palette("terracotta-studio")["green"] == "#c2410c"
    assert resolve_swiss_palette("magenta-slate")["accent"] == "#E11D84"
    assert resolve_swiss_palette("acid-graphite")["accent"] == "#84CC16"

    k_plan = pick_motion_variation(template="kinetic-promo", variation_seed=2)
    k_scenes = [
        {"type": t}
        for t in (
            "cursor_pill_headline",
            "blank_flash",
            "trash_painpoints",
            "cursor_select_zoom",
            "eye_pillars",
            "kinetic_beats",
            "cta_move",
            "outro_cursor",
        )
    ]
    k_re = apply_kinetic_variation_to_scenes(k_scenes, k_plan)
    assert k_re[0]["type"] == "cursor_pill_headline" and k_re[-1]["type"] == "outro_cursor"

    m_plan = pick_motion_variation(template="modular-saas", variation_seed=2)
    assert m_plan.visual_style["intro_style"] == "tunnel"
    assert m_plan.visual_style["tunnel_variant"] in {
        "bauhaus-classic",
        "prism-vortex",
        "geo-kaleidoscope",
    }
    m_scenes = [
        {"type": t}
        for t in (
            "minimal_story",
            "brand_intro",
            "hero_modal",
            "bento_showcase",
            "ai_prompt_modal",
            "ai_tree_builder",
            "skyline_outro",
        )
    ]
    m_re = apply_modular_variation_to_scenes(m_scenes, m_plan)
    assert m_re[0]["type"] == "minimal_story" and m_re[-1]["type"] == "skyline_outro"

    s_plan = pick_motion_variation(template="swiss-lab", variation_seed=2)
    s_scenes = [
        {"type": t}
        for t in (
            "init_radar",
            "type_verbs",
            "form_geometry",
            "particle_system",
            "depth_carousel",
            "bento_interface",
            "editorial_outro",
        )
    ]
    s_re = apply_swiss_variation_to_scenes(s_scenes, s_plan)
    assert s_re[0]["type"] == "init_radar" and s_re[-1]["type"] == "editorial_outro"

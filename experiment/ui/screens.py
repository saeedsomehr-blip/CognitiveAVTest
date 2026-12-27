from __future__ import annotations

import textwrap
from typing import Optional

from psychopy import core, event, visual
from psychopy.hardware import keyboard

from bidi.algorithm import get_display
import arabic_reshaper


INSTRUCTION_FONT = "Arial"


def _persian_ui_font(font: Optional[str]) -> Optional[str]:
    """Return the installed family name for known Persian font aliases."""
    if not font:
        return font
    normalized = str(font).replace("_", " ").replace("-", " ").casefold()
    if " ".join(normalized.split()) == "b nazanin":
        # Windows registers BNazanin.ttf under this family name.  Passing the
        # filename-style alias makes PsychoPy fall back to mixed glyph fonts.
        return "B Nazanin"
    return font


def _rtl_fa(text: str, line_width: Optional[int] = None) -> str:
    """
    Wrap logical Persian text, then reshape/apply BiDi one line at a time.

    PsychoPy's TextStim wraps from left to right.  If BiDi is applied to a whole
    paragraph first, automatic wrapping puts the beginning of an RTL paragraph
    on the last visual line.  Creating the logical lines before BiDi preserves
    their top-to-bottom order.
    """
    if not text:
        return text

    logical_lines = []
    for line in text.split("\n"):
        if not line or not line_width:
            logical_lines.append(line)
            continue
        logical_lines.extend(
            textwrap.wrap(
                line,
                width=line_width,
                break_long_words=False,
                break_on_hyphens=False,
            ) or [""]
        )

    return "\n".join(
        # Force an RTL base direction even on a line that contains a Latin
        # target/key name.  Otherwise the first Latin run can make PsychoPy
        # display the Persian text with unstable ordering.
        get_display(arabic_reshaper.reshape(line), base_dir="R") if line else ""
        for line in logical_lines
    )


def show_message_and_wait(
    win: visual.Window,
    kb: keyboard.Keyboard,
    message: str,
    continue_key: str = "space",
    quit_key: str = "escape",
    text_height: float = 0.06,
    wrap_width: Optional[float] = 1.4,
    lang: str = "en",
    font: Optional[str] = None,
    text_color="white",
    footer: str = "",
) -> None:
    """
    Displays a message and waits for a continue key.
    Pressing quit_key will exit immediately.
    """
    lang = (lang or "en").lower().strip()
    line_width = int(wrap_width / (text_height * 0.5)) if wrap_width else None
    lines = message.split("\n")
    if lang == "fa":
        font = _persian_ui_font(font)
        lines = _rtl_fa(message, line_width=line_width).split("\n")
        footer = _rtl_fa(footer)
    elif line_width:
        lines = [row for line in lines for row in (textwrap.wrap(line, line_width) or [""])]

    stim_kwargs = dict(
        win=win,
        height=text_height,
        # Lines are wrapped before shaping. A wide boundary prevents reflow.
        wrapWidth=6,
        color=text_color,
        alignText="center",
        anchorHoriz="center",
    )
    if font:
        stim_kwargs["font"] = font
    line_step = text_height * 1.5
    top_y = (len(lines) - 1) * line_step / 2 + (0.10 if footer else 0)
    stims = [visual.TextStim(**stim_kwargs, text=line, pos=(0, top_y - index * line_step))
             for index, line in enumerate(lines) if line]
    if footer:
        footer_kwargs = {**stim_kwargs, "height": 0.044}
        stims.append(visual.TextStim(**footer_kwargs, text=footer, pos=(0, -0.73)))

    kb.clearEvents()
    while True:
        for stim in stims:
            stim.draw()
        win.flip()

        keys = kb.getKeys(keyList=[continue_key, quit_key], waitRelease=False, clear=False)
        if not keys:
            continue

        k = keys[-1].name.lower()
        if k == quit_key.lower():
            win.close()
            core.quit()
        if k == continue_key.lower():
            return


def show_start_menu(
    win: visual.Window,
    kb: keyboard.Keyboard,
    *,
    lang: str = "en",
    font: Optional[str] = None,
    text_color="white",
    quit_key: str = "escape",
) -> Optional[str]:
    """
    In-window start menu with mouse interaction.
    Returns "run", "settings", or None if quit is requested.
    """
    lang = (lang or "en").lower().strip()
    is_fa = lang == "fa"
    if is_fa:
        font = _persian_ui_font(font)

    run_txt = "اجرای آزمون" if is_fa else "Run Test"
    settings_txt = "تنظیمات آزمون" if is_fa else "Settings"

    if is_fa:
        run_txt = _rtl_fa(run_txt)
        settings_txt = _rtl_fa(settings_txt)

    common_text_kwargs = {
        "win": win,
        "color": text_color,
    }
    if font:
        common_text_kwargs["font"] = font

    run_btn = visual.Rect(
        win=win,
        width=0.56,
        height=0.20,
        pos=(0.0, 0.0),
        fillColor=[-0.45, -0.45, -0.45],
        lineColor=text_color,
        lineWidth=2.0,
    )
    run_lbl = visual.TextStim(
        text=run_txt,
        pos=run_btn.pos,
        height=0.07,
        **common_text_kwargs,
    )

    settings_btn = visual.Rect(
        win=win,
        width=0.44,
        height=0.14,
        pos=(0.70, 0.82),
        fillColor=[-0.55, -0.55, -0.55],
        lineColor=text_color,
        lineWidth=2.0,
    )
    settings_lbl = visual.TextStim(
        text=settings_txt,
        pos=settings_btn.pos,
        height=0.05,
        **common_text_kwargs,
    )

    mouse = event.Mouse(win=win, visible=True)
    mouse.getPressed()
    prev_left = False

    while True:
        keys = kb.getKeys(keyList=[quit_key], waitRelease=False, clear=False)
        if keys:
            return None

        hovered_run = run_btn.contains(mouse)
        hovered_settings = settings_btn.contains(mouse)

        run_btn.fillColor = [-0.25, -0.25, -0.25] if hovered_run else [-0.45, -0.45, -0.45]
        settings_btn.fillColor = [-0.35, -0.35, -0.35] if hovered_settings else [-0.55, -0.55, -0.55]

        run_btn.draw()
        run_lbl.draw()
        settings_btn.draw()
        settings_lbl.draw()
        win.flip()

        left_pressed = bool(mouse.getPressed()[0])
        if left_pressed and not prev_left:
            if hovered_run:
                return "run"
            if hovered_settings:
                return "settings"
        prev_left = left_pressed


def show_run_plan_confirmation(
    win: visual.Window,
    kb: keyboard.Keyboard,
    *,
    plan_text: str,
    lang: str = "en",
    font: Optional[str] = None,
    text_color="white",
    continue_key: str = "space",
    quit_key: str = "q",
) -> str:
    """Show the resolved plan before participant entry."""
    fa = str(lang).lower() == "fa"
    footer = (
        "SPACE = START    |    S = SETTINGS    |    Q = CANCEL"
        if fa else "Space: Start    S: Settings    Q: Cancel"
    )
    text = plan_text
    if fa:
        font = _persian_ui_font(font)
        text = _rtl_fa(text, line_width=62)
    kwargs = dict(
        win=win, text=text, pos=(0, 0.10), height=0.050,
        wrapWidth=(6.0 if fa else 1.8), color=text_color,
        alignText="center", anchorHoriz="center",
    )
    if font:
        kwargs["font"] = font
    plan_stim = visual.TextStim(**kwargs)
    footer_kwargs = dict(
        win=win, text=footer, pos=(0, -0.82), height=0.040,
        wrapWidth=1.8, color=text_color, alignText="center",
        anchorHoriz="center",
    )
    footer_stim = visual.TextStim(**footer_kwargs)
    kb.clearEvents()
    while True:
        plan_stim.draw()
        footer_stim.draw()
        win.flip()
        keys = kb.getKeys(
            keyList=[continue_key, "s", quit_key], waitRelease=False, clear=True
        )
        if not keys:
            continue
        key = keys[-1].name.lower()
        if key == continue_key.lower():
            return "start"
        if key == "s":
            return "settings"
        return "cancel"

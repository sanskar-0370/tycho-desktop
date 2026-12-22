"""Read visible labels using UI Automation, then Windows OCR in memory."""

from __future__ import annotations

import asyncio
import io
import sys
from importlib import import_module
from typing import Any

from tycho.desktop.control.workflows import SECRET


def visible_text() -> str:
    if sys.platform != "win32":
        return ""
    ui = import_module("uiautomation")
    lines: list[str] = []
    with ui.UIAutomationInitializerInThread():
        root = ui.GetForegroundControl()
        for index, (c, _) in enumerate(ui.WalkControl(root, maxDepth=14)):
            if index > 450 or len(lines) > 60:
                break
            if c.ControlTypeName not in {"TextControl", "HyperlinkControl", "HeadingControl"}:
                continue
            if not c.IsOffscreen and not c.IsPassword and c.Name and not SECRET.search(c.Name):
                lines.append(str(c.Name))
    return "\n".join(dict.fromkeys(lines))[:1800]


async def recognize(image: Any) -> str:
    if sys.platform != "win32":
        return ""
    engine = import_module(
        "winrt.windows.media.ocr"
    ).OcrEngine.try_create_from_user_profile_languages()
    if not engine:
        return ""
    streams = import_module("winrt.windows.storage.streams")
    decoder = import_module("winrt.windows.graphics.imaging").BitmapDecoder
    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG")
    with streams.InMemoryRandomAccessStream() as stream:
        writer = streams.DataWriter(stream)
        writer.write_bytes(buf.getvalue())
        await writer.store_async()
        writer.detach_stream()
        stream.seek(0)
        bitmap = await (await decoder.create_async(stream)).get_software_bitmap_async()
        result = await engine.recognize_async(bitmap)
        return "\n".join(str(line.text) for line in result.lines if not SECRET.search(line.text))


def read_screen(cancelled: Any) -> str:
    try:
        text = visible_text()
        if len(text) > 25:
            return text
    except Exception:
        pass
    if cancelled():
        return ""
    from PIL import ImageGrab

    return asyncio.run(recognize(ImageGrab.grab()))[:1800]

"""Check one uploaded file and write a clean PDF. Runs alone in a separate process.

Uploaded files are untrusted, so this process has time and memory limits, no
secrets in its environment, and a crash here cannot take the worker down.
"""

import json
import resource
import sys

from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError

A4_INCHES = (8.27, 11.69)


class BadFile(Exception):
    pass


def convert_pdf(source: str, target: str, max_pages: int) -> int:
    try:
        reader = PdfReader(source)
        # Some PDFs are encrypted with an empty password and open normally for everyone.
        if reader.is_encrypted and not reader.decrypt(""):
            raise BadFile("The PDF is locked with a password.")
        count = len(reader.pages)
        if count == 0:
            raise BadFile("The PDF has no pages.")
        if count > max_pages:
            raise BadFile(f"The file has {count} pages. The limit is {max_pages}.")
        writer = PdfWriter()
        for page in reader.pages:  # copies only the pages: no scripts, forms or attachments
            writer.add_page(page)
        writer.write(target)
    except (PyPdfError, ValueError, KeyError, TypeError, AttributeError, IndexError) as e:
        raise BadFile("The PDF is damaged and cannot be read.") from e
    return count


def convert_image(source: str, target: str) -> int:
    try:
        with Image.open(source, formats=["JPEG", "PNG"]) as image:
            image = ImageOps.exif_transpose(image)
            if image.mode not in ("RGB", "L"):
                rgba = image.convert("RGBA")
                image = Image.new("RGB", rgba.size, "white")
                image.paste(rgba, mask=rgba.getchannel("A"))
            # Choose a resolution that makes the page fit on A4.
            short, long = sorted(image.size)
            dpi = max(short / A4_INCHES[0], long / A4_INCHES[1])
            image.save(target, "PDF", resolution=dpi)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as e:
        raise BadFile("The picture is damaged or too large.") from e
    return 1


def make_test_page(target: str, printer: str) -> int:
    page = Image.new("RGB", (1240, 1754), "white")  # A4 at 150 dpi
    draw = ImageDraw.Draw(page)
    draw.rectangle((60, 60, 1180, 1694), outline="black", width=3)
    draw.text((120, 140), "Cloud Printing test page", fill="black", font=ImageFont.load_default(56))
    draw.text((120, 240), printer, fill="black", font=ImageFont.load_default(34))
    draw.text(
        (120, 310),
        "If you can read this, the printer is ready.",
        fill="black",
        font=ImageFont.load_default(30),
    )
    for i, colour in enumerate(("cyan", "magenta", "yellow", "black")):
        draw.rectangle((120 + i * 250, 420, 320 + i * 250, 620), fill=colour)
    page.save(target, "PDF", resolution=150)
    return 1


def main() -> None:
    task = json.loads(sys.argv[1])
    resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    resource.setrlimit(resource.RLIMIT_CPU, (60, 60))
    resource.setrlimit(resource.RLIMIT_FSIZE, (500 * 1024**2, 500 * 1024**2))
    try:
        match task["kind"]:
            case "application/pdf":
                pages = convert_pdf(task["source"], task["target"], task["max_pages"])
            case "image/jpeg" | "image/png":
                pages = convert_image(task["source"], task["target"])
            case "test":
                pages = make_test_page(task["target"], task["printer"])
            case kind:
                raise BadFile(f"Files of type {kind} are not supported.")
        print(json.dumps({"pages": pages}))
    except BadFile as e:
        print(json.dumps({"error": str(e)}))


if __name__ == "__main__":
    main()

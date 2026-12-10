"""Original PDF and image fixtures for installed workflow checks."""

from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def catalog_pdf(path):
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    for lines in (
        ("Red satchel 19.00", "Blue backpack 39.00"),
        ("Yellow suitcase 72.50", "Green suitcase 65.00"),
    ):
        page = writer.add_blank_page(480, 640)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        content = DecodedStreamObject()
        content.set_data(
            (
                "BT /F1 18 Tf 36 580 Td 32 TL "
                + " T* ".join(f"({line}) Tj" for line in lines)
                + " ET"
            ).encode("ascii")
        )
        page.replace_contents(content)
    writer.write(path)


def scanned_page(path):
    image = Image.new("RGB", (950, 450), "white")
    pen = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=40)
    for y, name, price in (
        (100, "Yellow suitcase", "72.50"),
        (200, "Green suitcase", "65.00"),
    ):
        pen.text((60, y), name, font=font, fill="black")
        pen.text((480, y), price, font=font, fill="black")
    image.save(path, "PDF", resolution=150)


def drawings():
    bag = Image.new("RGB", (320, 240), "#daedfb")
    draw = ImageDraw.Draw(bag)
    draw.rounded_rectangle((142, 24, 183, 67), radius=8, outline="#25313c", width=8)
    draw.rounded_rectangle(
        (100, 48, 225, 200), radius=14, fill="#ffcf14", outline="#946000", width=5
    )
    for x in (120, 147, 174, 201):
        draw.line((x, 64, x, 183), fill="#d69604", width=5)
    for x in (123, 198):
        draw.ellipse((x - 8, 196, x + 8, 214), fill="#263137")
    tree = Image.new("RGB", bag.size, "#daedfb")
    draw = ImageDraw.Draw(tree)
    draw.rectangle((146, 152, 167, 220), fill="#745031")
    for y, half_width in ((15, 40), (45, 62), (78, 81)):
        draw.polygon(
            [(158, y), (158 - half_width, y + 96), (158 + half_width, y + 96)],
            fill="#166b34",
        )
    return tree, bag

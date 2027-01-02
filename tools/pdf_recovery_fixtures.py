"""Tiny generated PDFs for testing page selection and text recovery.

Use pypdf.apply_configuration(**SMALL_LIMITS) *only in the test reader*.
The writer never needs larger than a few hundred bytes per content stream.
"""

from io import BytesIO

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from tools.pdf_fixtures import cff_pdf


SMALL_LIMITS = {"stream_parsing_work_maximum_count": 64, "zlib_maximum_output_length": 128}


def _replacement_map(writer):
    # Force U+FFFD in place of C so tests can distinguish a damaged mapping
    # from the separate font warning, even when the proof word is present.
    cmap = DecodedStreamObject()
    cmap.set_data(b"""/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def
/CMapName /GeneratedMap def
/CMapType 2 def
1 begincodespacerange
<00> <FF>
endcodespacerange
2 beginbfchar
<41> <FFFD>
<42> <0046>
endbfchar
endcmap
CMapName currentdict /CMap defineresource pop
end end""")
    return writer._add_object(cmap)


def recovery_pdf(*kinds: str) -> bytes:
    """Make one physical page per kind. Proof words end with the 1-based page.

    normal: NormalProofN. font: CFF, GlyphProofN and ColumnBeta, with a
    two-column equation/symbol check. replacement: same font conflict,
    but CFF becomes U+FFFD followed by FF. token: TokenProofN. expansion:
    ExpansionProofN (must not be recovered). empty: no text.
    """
    writer = PdfWriter()
    for number, kind in enumerate(kinds, 1):
        if kind in {"font", "replacement"}:
            page = writer.add_page(PdfReader(BytesIO(cff_pdf())).pages[0])
            fonts = page["/Resources"]["/Font"]
            descriptor = fonts["/F1"]["/FontDescriptor"]
            # Duplicate a reference to the generated CFF, not a system font.
            descriptor[NameObject("/FontFile")] = descriptor.raw_get("/FontFile3")
            if kind == "replacement":
                fonts["/F1"][NameObject("/ToUnicode")] = _replacement_map(writer)
            data = (
                b"BT /F1 12 Tf 50 700 Td (ABB) Tj ET\n"
                + f"BT /F2 12 Tf 50 670 Td (GlyphProof{number}) Tj ET\n".encode()
                + b"BT /F2 12 Tf 50 650 Td (1 + 2 = 3) Tj ET\n"
                b"BT /F2 12 Tf 330 670 Td (ColumnBeta) Tj ET\n"
                b"BT /F2 12 Tf 330 650 Td (x \\261 y) Tj ET\n"
            )
        else:
            if kind not in {"normal", "token", "expansion", "empty"}:
                raise ValueError(f"Unknown fixture page kind: {kind}")
            page = writer.add_blank_page(width=612, height=792)
            fonts = DictionaryObject()
            page["/Resources"][NameObject("/Font")] = fonts
            data = f"BT /F2 12 Tf 50 700 Td ({kind.title()}Proof{number}) Tj ET\n".encode()
            if kind == "empty":
                data = b""
            elif kind == "token":
                data += b"q Q " * 40
            elif kind == "expansion":
                data += b" " * 128
        fonts[NameObject("/F2")] = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
            NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        })
        stream = DecodedStreamObject()
        stream.set_data(data)
        page.replace_contents(stream.flate_encode() if kind == "expansion" else stream)
    target = BytesIO()
    writer.write(target)
    return target.getvalue()

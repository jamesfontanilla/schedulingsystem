"""Security limits shared by the curriculum and schedule XLSX readers."""

from __future__ import annotations

from zipfile import BadZipFile, ZipFile

from defusedxml import ElementTree
from defusedxml.common import DTDForbidden, EntitiesForbidden, ExternalReferenceForbidden


MAX_WORKBOOK_PART_BYTES = 20 * 1024 * 1024


def read_xml_part(workbook: ZipFile, name: str) -> "ElementTree.Element":
    """Read and safely parse one bounded XML part from an XLSX archive."""
    info = workbook.getinfo(name)
    if info.file_size > MAX_WORKBOOK_PART_BYTES:
        raise ValueError(
            f"Workbook part '{name}' exceeds the {MAX_WORKBOOK_PART_BYTES // (1024 * 1024)} MB limit"
        )
    try:
        with workbook.open(info) as part:
            xml_bytes = part.read(MAX_WORKBOOK_PART_BYTES + 1)
    except (BadZipFile, RuntimeError) as error:
        raise ValueError(f"Workbook part '{name}' could not be read") from error
    if len(xml_bytes) > MAX_WORKBOOK_PART_BYTES:
        raise ValueError(
            f"Workbook part '{name}' exceeds the {MAX_WORKBOOK_PART_BYTES // (1024 * 1024)} MB limit"
        )
    try:
        return ElementTree.fromstring(
            xml_bytes,
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
    except (DTDForbidden, EntitiesForbidden, ExternalReferenceForbidden) as error:
        raise ValueError("The workbook XML declares entities and was rejected") from error

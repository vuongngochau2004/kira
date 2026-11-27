"""Regenerate the digital Vietnamese evaluation PDFs with PyMuPDF's bundled fonts."""

from pathlib import Path

import pymupdf

DIRECTORY = Path(__file__).resolve().parent
EDITIONS = {
    2025: [
        (
            "Điều 1. Phạm vi áp dụng",
            "Quy chế áp dụng cho nhân viên của Trung tâm Sao Mai kể từ ngày 01 tháng 01 năm 2025.",
        ),
        (
            "Điều 2. Thẩm quyền phê duyệt",
            "Trưởng phòng trực tiếp phê duyệt đơn nghỉ phép năm của nhân viên.",
        ),
        (
            "Điều 3. Bàn giao công việc",
            "Nhân viên lập danh sách công việc cần bàn giao trước ngày nghỉ.",
        ),
    ],
    2026: [
        (
            "Điều 1. Phạm vi áp dụng",
            "Quy chế áp dụng cho nhân viên của Trung tâm Sao Mai kể từ ngày 01 tháng 01 năm 2026.",
        ),
        ("Điều 2. Tiếp nhận đơn", "Nhân viên nộp đơn nghỉ phép năm qua Cổng Nhân sự."),
        (
            "Điều 3. Thẩm quyền phê duyệt",
            "Giám đốc nhân sự phê duyệt đơn nghỉ phép năm của nhân viên.",
        ),
    ],
}


def generate() -> None:
    for year, provisions in EDITIONS.items():
        with pymupdf.open() as doc:
            for index, (heading, provision) in enumerate(provisions, start=1):
                page = doc.new_page(width=595, height=842)
                if index == 1:
                    page.insert_htmlbox(
                        (55, 48, 540, 145),
                        f"<p>Trung tâm Sao Mai · Tài liệu giả lập</p>"
                        f"<h1>Quy chế nghỉ phép năm {year}</h1>",
                    )
                page.insert_htmlbox((55, 160, 540, 215), f"<h2>{heading}</h2>")
                page.insert_htmlbox((55, 217, 540, 330), f"<p>{provision}</p>")
                page.insert_htmlbox((55, 774, 540, 810), f"<p>Trang {index}</p>")
            doc.subset_fonts()
            doc.save(
                DIRECTORY / f"quy-che-nghi-phep-{year}.pdf",
                deflate=True,
                garbage=4,
                no_new_id=True,
            )


if __name__ == "__main__":
    generate()

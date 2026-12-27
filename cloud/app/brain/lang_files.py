"""What she says of a file she makes for him (`tools_files`): phrases of `lang`."""

PHRASES = {
    "pdf_ready": {"ar": "جهّزت «{name}» كملف بي دي إف 📎", "en": "Here's «{name}» as a PDF 📎"},
    "pdf_voice": {"ar": "الملف ما بينبعت بالمكالمة. اطلبه مني بالشات وبيوصلك جاهز.",
                  "en": "I can't hand you a file on a call. Ask me in the chat and you'll get it ready."},
    "pdf_empty": {"ar": "شو بدك يكون بالملف؟", "en": "What should the file have in it?"},
    "pdf_letters": {"ar": "ما قدرت أعمل الملف: فيه أحرف ما بعرف أكتبها جواته ({letters}). بكتب عربي وإنجليزي.",
                    "en": "I couldn't make the file: it has letters I can't write in it ({letters}). I can write Arabic and English."},
    "pdf_size": {"ar": "هالملف كبير كتير على بي دي إف. خلّيني أعمل جزء منه، أو ملف جدول.",
                 "en": "That's too much for a PDF. Let me make part of it, or a spreadsheet file."},
    "pdf_failed": {"ar": "ما قدرت أجهّز ملف «{name}» هلّق.", "en": "I couldn't make «{name}» into a PDF just now."},
    "pdf_bad_line": {"ar": "ما فهمت كمية أو سعر «{name}». قديش بالزبط؟",
                     "en": "I didn't get the quantity or price of «{name}». How much exactly?"},
    # The words printed on an offer or an invoice, in the file's own language.
    "pdf_item": {"ar": "البند", "en": "Item"},
    "pdf_qty": {"ar": "الكمية", "en": "Qty"},
    "pdf_price": {"ar": "السعر", "en": "Price"},
    "pdf_sum": {"ar": "المجموع", "en": "Total"},
    "step_pdf_make": {"ar": "بجهّز الملف", "en": "Making the file"},
    "tool_said_pdf_make": {"ar": "ملفات بي دي إف", "en": "making PDF files"},
}
